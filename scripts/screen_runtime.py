"""Gemini 有限次數讀取；統計每次嘗試，不記金鑰、原話或模型原始錯誤。"""
import hashlib
import json
import os
import re
import time
from pathlib import Path
from screen_contracts import SYSTEM, prompt, schema


def tpm_wait(now, sent, est, tpm, window=60.0):
    """每分鐘輸入 token 上限：要等幾秒，最近 window 秒送出的估計量加上這一次才不超過 tpm。sent＝[(時間, token)]。"""
    if est >= tpm:
        return max(0.0, max((t for t, _ in sent), default=now - window) + window - now)
    recent = sorted((t, k) for t, k in sent if now - t < window)
    total = sum(k for _, k in recent)
    wait = 0.0
    for t, k in recent:
        if total + est <= tpm:
            break
        total -= k
        wait = t + window - now
    return max(0.0, wait)


def shown_model():
    """清單與高解析度覆核用的模型。
    2026/12/07 管理者先說以 3.1-flash-lite 主測（舊清單模式 12/07 實跑 3.1 對 21／22、3.5 對 14／22），
    同日改裁示：用 3.5-flash-lite（知識較多）在補完行情核對與高解析度覆核的時間軸模式重試。
    SCREEN_SHOWN_MODEL 可改；失敗時照常換備援模型，實際回答的模型記在 metrics 的 model 欄。"""
    return os.environ.get('SCREEN_SHOWN_MODEL', '').strip() or 'gemini-3.5-flash-lite'


def request_timeout():
    """單次請求逾時秒數（15 分鐘片段實測 4–28 秒，偶爾超過 75 秒）。"""
    return float(os.environ.get('SCREEN_TIMEOUT_SECONDS', '150'))


class Reader:
    def __init__(self):
        import transcript as tx
        from google import genai
        keys = tx.gemini_keys()
        if not keys:
            raise RuntimeError('未設定 Gemini 金鑰')
        # 同專案金鑰不輪替來繞過 RPM／RPD；驗證失敗請管理者修設定。
        self.client = genai.Client(api_key=keys[0], http_options={
            'timeout': int(request_timeout() * 1000), 'retry_options': {'attempts': 1}})
        self.timeout = request_timeout()
        primary = os.environ.get('SCREEN_MODEL', '').strip() or tx.GEMINI_MODEL
        self.models = list(dict.fromkeys([primary] + list(tx.GEMINI_FALLBACK_MODELS)))
        self.used, self.attempts, self.last_send = [], 0, -1e9
        self.deadline = time.monotonic() + float(os.environ.get('SCREEN_BUDGET_SECONDS', '480'))
        # 2026/12/07 管理者：有效請求（成功或非 503 錯誤）與總嘗試（含 503）分開算；503 不吃 token，不該提早截斷覆核
        self.max_calls = int(os.environ.get('SCREEN_MAX_REQUESTS', '12'))
        self.max_attempts = int(os.environ.get('SCREEN_MAX_ATTEMPTS', '') or self.max_calls + 8)
        self.effective = 0
        self.consec_503, self.breaker_until = {}, {}
        self.path = Path(os.environ.get('SCREEN_METRICS_PATH', 'scratch/screen-identify/metrics.jsonl'))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.thinking = os.environ.get('SCREEN_THINKING', 'low')
        self.resolution = os.environ.get('SCREEN_RESOLUTION', 'default').lower()
        self.fps = float(os.environ.get('SCREEN_FPS', '0.5'))
        self.blocked = False
        self.total_input = 0
        self.input_budget = int(os.environ.get('SCREEN_INPUT_BUDGET', '1800000'))

    def request(self, url, start, end, system, text, output_schema, fps=None, resolution=None, model=None):
        from google.genai import types
        if getattr(self, 'blocked', False):
            raise RuntimeError('本輪已遇專案限流，停止後續片段請求')
        fps = self.fps if fps is None else fps
        res_mode = (self.resolution if resolution is None else str(resolution)).lower()
        if not 0 < fps <= 2 or self.thinking not in ('low', 'minimal'):
            raise RuntimeError('不合法的 fps 或 thinking 設定')
        if res_mode not in ('default', 'low', 'medium', 'high'):
            raise RuntimeError('不合法的解析度')
        frame_tok = {'default': 70, 'low': 70, 'medium': 140, 'high': 280}[res_mode]
        last, prev_use = '未執行', None
        self.last_statuses = []          # 本次呼叫每次嘗試的結果（HTTP 狀態或 'ok'），清單退避重試用
        for n in range(2):
            # 實測 12/07：聲音約 30 tok/s，影片預設/low 約 70 tok/幀、medium 約 140、high 約 280
            est = int((end - start) * (30 + frame_tok * fps)) + 2000
            sent = getattr(self, 'sent', [])
            wait = max(0, 5 - (time.monotonic() - self.last_send),
                       tpm_wait(time.monotonic(), sent, est, int(os.environ.get('SCREEN_TPM', '200000'))))
            max_attempts = getattr(self, 'max_attempts', None) or self.max_calls + 8
            if (getattr(self, 'effective', self.attempts) >= self.max_calls or self.attempts >= max_attempts
                    or time.monotonic() + wait + self.timeout > self.deadline or self.total_input >= self.input_budget):
                raise RuntimeError('達到本輪時間／請求／輸入用量預算')
            time.sleep(wait)
            order = ([model] + [m for m in self.models if m != model]) if model else list(self.models)
            # 503 熔斷：同一模型連續 2 次 503，冷卻期內（SCREEN_BREAKER_SECONDS，預設 90 秒）改先打其他模型
            until = getattr(self, 'breaker_until', {})
            tripped = [m for m in order if until.get(m, 0) > time.monotonic()]
            if tripped and len(tripped) < len(order):
                order = [m for m in order if m not in tripped] + tripped
            # 重試一律換一個剛才沒用過的模型（熔斷剛跳起時不會又打回同一個）
            use = order[0] if n == 0 else next((m for m in order if m != prev_use), order[-1])
            prev_use = use
            config = dict(system_instruction=system, response_mime_type='application/json',  # Gemini 3 建議溫度維持預設，不設 0
                          max_output_tokens=int(os.environ.get('SCREEN_MAX_OUTPUT', '8192')))
            # SCREEN_SCHEMA=off：不用 response_schema（2026/11/12 實跑：3.5-flash-lite 加 schema 後四段都回空陣列），格式由 parse_report 逐筆檢查。
            if os.environ.get('SCREEN_SCHEMA', 'on').strip().lower() != 'off':
                config['response_schema'] = output_schema
            if re.search(r'gemini-3(?:\.|-)', use):
                config['thinking_config'] = types.ThinkingConfig(thinking_level=self.thinking)
            if res_mode != 'default':
                config['media_resolution'] = 'MEDIA_RESOLUTION_' + res_mode.upper()
            # 400 不自動移除 fps/schema；要測相容性，另開明確設定的實驗。
            cfg = types.GenerateContentConfig(**config)
            part = types.Part(file_data=types.FileData(file_uri=url),
                              video_metadata=types.VideoMetadata(start_offset=f'{start}s', end_offset=f'{end}s', fps=fps))
            # 將 fps 與 resolution 納入指紋，避免不同 fps 共用相同 request_hash
            ident = hashlib.sha256(json.dumps([url, start, end, fps, res_mode, use, text, config], sort_keys=True, default=str).encode()).hexdigest()
            self.attempts += 1
            self.sent = sent + [(time.monotonic(), est)]
            self.last_send = began = time.monotonic()
            record = dict(request_hash=ident, model=use, start=start, end=end, fps=fps,
                          resolution=res_mode, thinking=self.thinking, attempt=self.attempts,
                          breaker=bool(tripped and use not in tripped))
            try:
                res = self.client.models.generate_content(model=use,
                    contents=types.Content(role='user', parts=[part, types.Part(text=text)]), config=cfg)
            except Exception as exc:
                status = getattr(exc, 'code', None) or getattr(exc, 'status_code', None)
                record.update(status='error', http_status=status if isinstance(status, int) else None,
                              error_type=type(exc).__name__, input_tokens=None, output_tokens=None)
                last = f'{type(exc).__name__} HTTP {status if isinstance(status, int) else "unknown"}'
                self._record(record, began)
                self.last_statuses.append(status if isinstance(status, int) else type(exc).__name__)
                if status == 503:
                    c = getattr(self, 'consec_503', None)
                    if c is None:
                        c = self.consec_503 = {}
                    c[use] = c.get(use, 0) + 1
                    if c[use] >= 2:
                        if not hasattr(self, 'breaker_until'):
                            self.breaker_until = {}
                        self.breaker_until[use] = time.monotonic() + float(os.environ.get('SCREEN_BREAKER_SECONDS', '90'))
                        c[use] = 0
                else:
                    self.effective = getattr(self, 'effective', 0) + 1
                # 不把錯誤全文印到公開 Actions log。
                # 2026/11/12 兩次讀取實跑：一分鐘內送出約 26.7 萬 token 後第 6 個請求 429（每分鐘 token 上限）。
                # 第一次 429 等 65 秒換備援模型重試一次；再 429 才停止本輪（可能是每日額度）。
                if (status == 429 and n == 0 and not getattr(self, 'waited_429', False)
                        and time.monotonic() + 65 + self.timeout < self.deadline):
                    self.waited_429 = True
                    time.sleep(65)
                    continue
                if status == 429:
                    self.blocked = True
                    # 可能是專案 RPM/TPM/RPD，停止本輪，不能換三把同專案金鑰重送。
                    raise RuntimeError('專案限流／額度不足；本輪停止，排程稍後再處理') from None
                # 2026/11/12 實跑：45–60 分那段讀到 75 秒逾時（沒有 HTTP 狀態）就整段沒了；逾時、網路錯與 5xx 都換備援模型重試一次。
                if n == 0 and (not isinstance(status, int) or status in (500, 502, 503, 504)):
                    continue
                raise RuntimeError(last) from None
            self.effective = getattr(self, 'effective', 0) + 1
            self.last_statuses.append('ok')
            if getattr(self, 'consec_503', None) is not None:
                self.consec_503[use] = 0
            usage = getattr(res, 'usage_metadata', None)
            get = lambda k: getattr(usage, k, None) if usage else None
            record.update(status='received', input_tokens=get('prompt_token_count'),
                          output_tokens=get('candidates_token_count'), thinking_tokens=get('thoughts_token_count'),
                          cached_tokens=get('cached_content_token_count'), total_tokens=get('total_token_count'))
            self.total_input += record['input_tokens'] or 0
            candidates = getattr(res, 'candidates', None) or []
            finish = str(getattr(candidates[0], 'finish_reason', '')) if candidates else ''
            record['finish_reason'] = finish
            self._record(record, began)
            if finish not in ('STOP', 'FinishReason.STOP') or not res.text:
                raise RuntimeError('模型輸出未完整結束；該段不可當成功空結果')
            self.used.append(use)
            return res.text
        raise RuntimeError(last)

    def _record(self, data, began):
        data['latency_seconds'] = round(time.monotonic() - began, 3)
        with self.path.open('a', encoding='utf-8') as f:
            f.write(json.dumps(data, ensure_ascii=False) + '\n')

    def read(self, url, start, end, learned=()):
        # extra_note：指定片段重讀（--window）時多加的一句；一般整段讀取是空字串。
        return self.request(url, start, end, SYSTEM, prompt(start, end, learned) + getattr(self, 'extra_note', ''),
                            schema(start, end))

    def read_shown(self, url, start, end, fps=None, resolution=None):
        """畫面股票清單初掃：只讀左上角標題列，建議搭配 7.5 分鐘切段與 fps=1.0。"""
        from screen_contracts import SHOWN_SYSTEM, shown_prompt
        fps = float(os.environ.get('SCREEN_SHOWN_FPS', '0.25')) if fps is None else fps
        res = os.environ.get('SCREEN_SHOWN_RESOLUTION', '').strip() or resolution
        shown_schema = {'type': 'array', 'items': {'type': 'object', 'properties': {
            k: {'type': 'string'} for k in ('from', 'to', 'raw_title', 'screen_name', 'screen_code', 'screen_price', 'anchor', 'scene', 'confidence', 'note')}}}
        ask = lambda: self.request(url, start, end, SHOWN_SYSTEM, shown_prompt(start, end), shown_schema, fps=fps,
                                   resolution=res, model=shown_model())
        try:
            return ask()
        except RuntimeError:
            # 2026/12/07 管理者：清單片段主、備援模型都 503 → 等 SCREEN_LIST_BACKOFF 秒（預設 75）再試一次（先主模型）。
            # 只吃總嘗試次數（503 不算有效請求）；等之前先確認不超過本輪時限；每個清單片段只退避這一輪。
            sts = list(getattr(self, 'last_statuses', []))
            backoff = float(os.environ.get('SCREEN_LIST_BACKOFF', '75'))
            if not (len(sts) >= 2 and all(st == 503 for st in sts)
                    and time.monotonic() + backoff + self.timeout < self.deadline):
                raise
            print(f'    清單 {start}–{end} 秒：主、備援模型都 503，等 {backoff:.0f} 秒再試一次')
            time.sleep(backoff)
            self.breaker_until = {}      # 等過冷卻：照原順序先試主模型
            return ask()

    def read_shown_verify(self, url, start, end, candidates=()):
        """第二階段高解析度短片段覆核：預設 fps=1.0、media_resolution=high，用來把模糊／名稱不一致轉為清楚。"""
        from screen_contracts import SHOWN_SYSTEM, shown_verify_prompt
        fps = float(os.environ.get('SCREEN_VERIFY_FPS', '1.0'))
        res = os.environ.get('SCREEN_VERIFY_RESOLUTION', 'high').strip() or 'high'
        shown_schema = {'type': 'array', 'items': {'type': 'object', 'properties': {
            k: {'type': 'string'} for k in ('from', 'to', 'raw_title', 'screen_name', 'screen_code', 'screen_price', 'anchor', 'scene', 'confidence', 'note')}}}
        return self.request(url, start, end, SHOWN_SYSTEM, shown_verify_prompt(start, end, candidates), shown_schema, fps=fps, resolution=res,
                            model=shown_model())

    def read_cue(self, url, start, end, learned=()):
        """前後約 10 秒的重讀（2026/12/01）：短片段用每秒一張畫面，看清左上角的代號。"""
        from screen_contracts import cue_note
        fps = float(os.environ.get('SCREEN_CUE_FPS', '1'))
        return self.request(url, start, end, SYSTEM, prompt(start, end, learned) + cue_note(start, end),
                            schema(start, end), fps=fps)
