/**
 * 盤勢有據：布林通道「7 大反轉與量價複合次級形態」獨立判定模組
 *
 * 設計原則：
 * 1. 零侵入 BB-CORE：不修改既有 6 大主形態與未還原日 K 計算，僅作為副判定層疊加。
 * 2. 嚴格優先、模糊不顯示：所有條件均為可量化數值，未達門檻一律回傳空陣列。
 * 3. 支援進階自訂參數：使用者可自訂均線週期 (maPeriod) 與獨立布林爆量倍數 (volMult)。
 * 4. 零 emoji、零箭頭符號、合規用語（以「觀察點」「操作思路」呈現）。
 *
 * 適用資料：逐日未還原 OHLCV 陣列，由舊到新排序：
 * [{ date: '2026-11-20', open, high, low, close, volume }, ...]
 */

export const DEFAULT_SUB_SIGNAL_OPTS = Object.freeze({
  maPeriod: 20,           // 布林中軌均線週期（5~60，預設 20）
  bbStd: 2.0,             // 布林標準差倍數（預設 2.0）
  volMaPeriod: 20,        // 均量計算週期（預設 20）
  volMult: 2.0,           // 爆量倍數（預設 2.0；前端預設繼承個股警示設定，進階可獨立覆寫）
  useVolumeFilterForB: true, // B 類結構反轉是否啟用量能確認（供三段回測 A/B 切換）
  squeezeBwMax: 0.15,     // 縮口假突破／假跌破之真縮口帶寬上限（15%）
  maxLagDays: 10,         // W 底／M 頭右腳（右頭）至頸線確認之最大交易日距離
  enabledFlags: Object.freeze({
    selling_climax: true,     // 爆量止跌
    volume_breakdown: true,   // 爆量破底
    volume_breakout: true,    // 爆量加速
    buying_climax: true,      // 高檔爆量力竭
    w_bottom: true,           // W 底反轉
    m_top: true,              // M 頭反轉
    head_fake_bear: true,     // 縮口假突破
    head_fake_bull: true,     // 縮口假跌破
  }),
});

export const SUB_SIGNAL_META = Object.freeze({
  volume_breakdown: {
    id: 'volume_breakdown',
    label: '爆量破底',
    category: 'volume_combo',
    bias: 'bear',
    priority: 10,
    note: '下降通道中帶量收在低檔並跌破近五日收盤，屬於空方動能延續訊號；操作思路以控管風險與觀察止跌量縮為主，不急於左側承接。',
  },
  buying_climax: {
    id: 'buying_climax',
    label: '高檔力竭',
    category: 'volume_combo',
    bias: 'bear',
    priority: 20,
    note: '上漲通道高位爆量卻留長上影或收黑於低檔，顯示高檔換手與獲利了結賣壓湧現；操作思路可觀察分批調節節奏並留意中軌支撐。',
  },
  selling_climax: {
    id: 'selling_climax',
    label: '爆量止跌',
    category: 'volume_combo',
    bias: 'bull',
    priority: 30,
    note: '下跌通道觸及下軌後爆量收長下影或中紅於高檔，顯示低檔承接買盤進場；操作思路可列為止跌觀察點，留意後續是否守穩低點且不再破底。',
  },
  volume_breakout: {
    id: 'volume_breakout',
    label: '爆量加速',
    category: 'volume_combo',
    bias: 'bull',
    priority: 40,
    note: '偏多通道中帶量收實體紅 K 於上軌強勢區，屬於動能加速訊號；操作思路可追蹤沿軌強勢節奏，並以中軌或前低作為防守觀察位。',
  },
  head_fake_bear: {
    id: 'head_fake_bear',
    label: '假突破',
    category: 'structure_reversal',
    bias: 'bear',
    priority: 50,
    note: '低波動縮口後短線突破上軌卻無量站不穩，反手放量跌回中軌下方；操作思路須防範誘多轉空風險，留意前波低點支撐力道。',
  },
  head_fake_bull: {
    id: 'head_fake_bull',
    label: '假跌破',
    category: 'structure_reversal',
    bias: 'bull',
    priority: 60,
    note: '低波動縮口後短線跌破下軌隨即放量站回中軌上方；操作思路可觀察誘空轉多契機，留意是否續守中軌並朝上軌推進。',
  },
  w_bottom: {
    id: 'w_bottom',
    label: 'W底反轉',
    category: 'structure_reversal',
    bias: 'bull',
    priority: 70,
    note: '左腳測破下軌、右腳位階墊高未再深破且已站上兩腳間頸線，屬於結構轉強觀察點；操作思路可留意頸線回測支撐與量能續航。',
  },
  m_top: {
    id: 'm_top',
    label: 'M頭反轉',
    category: 'structure_reversal',
    bias: 'bear',
    priority: 80,
    note: '左頭衝破上軌、右頭力道轉弱且已跌破兩頭間頸線，屬於高檔結構轉弱警戒；操作思路以檢視持股水位與留意中下軌壓力為主。',
  },
});

export const DISCLAIMER_TEXT = '依影片口訣與技術分析公開定義整理，僅供盤勢觀察，不構成投資建議。';

/**
 * 計算逐日布林通道與均量序列（與 BB-CORE 採用母體標準差口徑對齊）
 * @param {Array<{date:string, open:number, high:number, low:number, close:number, volume:number}>} bars
 * @param {object} opts
 */
export function computeIndicatorsSeries(bars, opts = {}) {
  const maPeriod = clampInt(opts.maPeriod ?? DEFAULT_SUB_SIGNAL_OPTS.maPeriod, 5, 60);
  const bbStd = Number.isFinite(opts.bbStd) && opts.bbStd > 0 ? opts.bbStd : DEFAULT_SUB_SIGNAL_OPTS.bbStd;
  const volMaPeriod = clampInt(opts.volMaPeriod ?? DEFAULT_SUB_SIGNAL_OPTS.volMaPeriod, 5, 60);

  const n = bars.length;
  const series = new Array(n);

  for (let i = 0; i < n; i++) {
    const b = bars[i];
    let mid = null;
    let std = null;
    let upper = null;
    let lower = null;
    let pctB = null;
    let bw = null;
    let vma = null;

    if (i >= maPeriod - 1) {
      let sum = 0;
      for (let j = i - maPeriod + 1; j <= i; j++) sum += bars[j].close;
      mid = sum / maPeriod;

      let sq = 0;
      for (let j = i - maPeriod + 1; j <= i; j++) {
        const d = bars[j].close - mid;
        sq += d * d;
      }
      std = Math.sqrt(sq / maPeriod);
      upper = mid + bbStd * std;
      lower = mid - bbStd * std;

      const bandSpan = upper - lower;
      pctB = bandSpan > 1e-9 ? (b.close - lower) / bandSpan : 0.5;
      bw = mid > 1e-9 ? bandSpan / mid : 0;
    }

    if (i >= volMaPeriod - 1) {
      let vSum = 0;
      let vCount = 0;
      for (let j = i - volMaPeriod + 1; j <= i; j++) {
        if (Number.isFinite(bars[j].volume) && bars[j].volume >= 0) {
          vSum += bars[j].volume;
          vCount++;
        }
      }
      vma = vCount === volMaPeriod ? vSum / volMaPeriod : null;
    }

    const sMid = (i >= 5 && mid !== null && series[i - 5].mid !== null && series[i - 5].mid > 1e-9)
      ? (mid - series[i - 5].mid) / series[i - 5].mid
      : null;

    const range = b.high - b.low;
    const closePos = range > 1e-9 ? (b.close - b.low) / range : 0.5;
    const body = Math.abs(b.close - b.open);
    const upperWick = b.high - Math.max(b.open, b.close);
    const lowerWick = Math.min(b.open, b.close) - b.low;
    const prevClose = i > 0 ? bars[i - 1].close : null;
    const pctChg = (prevClose && prevClose > 1e-9) ? (b.close - prevClose) / prevClose : 0;

    series[i] = {
      ...b,
      mid,
      std,
      upper,
      lower,
      pctB,
      bw,
      vma,
      sMid,
      range,
      closePos,
      body,
      upperWick,
      lowerWick,
      pctChg,
    };
  }

  return series;
}

/**
 * 偵測指定索引日（預設最後一日）的 7 大布林反轉與量價複合次級形態
 *
 * @param {Array<object>} bars - 由舊到新排序的逐日 OHLCV
 * @param {object} bbState - BB-CORE 輸出的主形態狀態，例如 { shapeName: '三線齊跌' }
 * @param {object} userOpts - 進階參數與開關
 * @param {number} [targetIndex] - 指定檢查日索引（回測用），預設 bars.length - 1
 * @returns {{ primary: object|null, matches: Array<object>, metrics: object, disclaimer: string }}
 */
export function detectBollingerSubBadges(bars, bbState = {}, userOpts = {}, targetIndex = null) {
  const opts = {
    ...DEFAULT_SUB_SIGNAL_OPTS,
    ...userOpts,
    enabledFlags: {
      ...DEFAULT_SUB_SIGNAL_OPTS.enabledFlags,
      ...(userOpts.enabledFlags || {}),
    },
  };

  if (!Array.isArray(bars) || bars.length === 0) {
    return { primary: null, matches: [], metrics: {}, disclaimer: DISCLAIMER_TEXT };
  }

  const idx = targetIndex === null ? bars.length - 1 : targetIndex;
  const minBars = Math.max(opts.maPeriod, opts.volMaPeriod) + 5;
  if (idx < minBars || idx >= bars.length) {
    return { primary: null, matches: [], metrics: {}, disclaimer: DISCLAIMER_TEXT };
  }

  const series = computeIndicatorsSeries(bars.slice(0, idx + 1), opts);
  const cur = series[idx];
  if (cur.mid === null || cur.upper === null || cur.lower === null) {
    return { primary: null, matches: [], metrics: {}, disclaimer: DISCLAIMER_TEXT };
  }

  const shape = String(bbState.shapeName || bbState.shape || '');
  const isBearMain = shape === '三線齊跌' || shape === '開口向下';
  const isBullMain = shape === '三線齊上' || shape === '開口向上';

  const hasValidVol = Number.isFinite(cur.volume) && cur.volume > 0 && Number.isFinite(cur.vma) && cur.vma > 0;
  const volRatio = hasValidVol ? cur.volume / cur.vma : null;
  const volSpike = hasValidVol && volRatio >= opts.volMult;

  const matches = [];

  // =========================================================================
  // A 類：4 種量價複合次級形態（嚴格日 K OHLCV）
  // =========================================================================
  if (volSpike) {
    // A1. 爆量止跌 (Selling Climax)
    if (
      opts.enabledFlags.selling_climax &&
      isBearMain &&
      cur.low <= cur.lower * 1.005 &&
      cur.closePos >= 0.60 &&
      (cur.close > cur.open || cur.lowerWick >= cur.body * 1.5)
    ) {
      matches.push(buildMatch('selling_climax', {
        volRatio: round2(volRatio),
        closePos: round2(cur.closePos),
        pctB: round2(cur.pctB),
        lowVsLowerPct: round2((cur.low / cur.lower - 1) * 100),
      }));
    }

    // A2. 爆量破底 (Volume Breakdown)
    const minPrev5Close = minCloseInRange(series, Math.max(0, idx - 5), idx - 1);
    if (
      opts.enabledFlags.volume_breakdown &&
      isBearMain &&
      cur.pctB <= 0.20 &&
      cur.close < cur.open &&
      cur.closePos <= 0.35 &&
      minPrev5Close !== null &&
      cur.close <= minPrev5Close
    ) {
      matches.push(buildMatch('volume_breakdown', {
        volRatio: round2(volRatio),
        closePos: round2(cur.closePos),
        pctB: round2(cur.pctB),
        minPrev5Close: round2(minPrev5Close),
      }));
    }

    // A3. 爆量加速 (Volume Breakout)
    if (
      opts.enabledFlags.volume_breakout &&
      isBullMain &&
      cur.pctB >= 0.80 &&
      cur.close > cur.open &&
      cur.closePos >= 0.67 &&
      cur.pctChg >= 0.02
    ) {
      matches.push(buildMatch('volume_breakout', {
        volRatio: round2(volRatio),
        closePos: round2(cur.closePos),
        pctB: round2(cur.pctB),
        pctChgPct: round2(cur.pctChg * 100),
      }));
    }

    // A4. 高檔爆量力竭 (Buying Climax)
    if (
      opts.enabledFlags.buying_climax &&
      isBullMain &&
      cur.high >= cur.upper * 0.995 &&
      (cur.close < cur.open || cur.upperWick >= cur.body * 1.5) &&
      cur.closePos <= 0.40
    ) {
      matches.push(buildMatch('buying_climax', {
        volRatio: round2(volRatio),
        closePos: round2(cur.closePos),
        pctB: round2(cur.pctB),
        highVsUpperPct: round2((cur.high / cur.upper - 1) * 100),
      }));
    }
  }

  // =========================================================================
  // B 類：3 種結構反轉次級形態（Stage 2 校準 ＋ 逐日量能濾網）
  // =========================================================================

  // B1. W 底反轉（空轉多）
  if (opts.enabledFlags.w_bottom) {
    const wDetail = detectWBottom(series, idx, opts);
    if (wDetail) matches.push(buildMatch('w_bottom', wDetail));
  }

  // B2. M 頭反轉（多轉空）
  if (opts.enabledFlags.m_top) {
    const mDetail = detectMTop(series, idx, opts);
    if (mDetail) matches.push(buildMatch('m_top', mDetail));
  }

  // B3. 縮口假突破／縮口假跌破（Head Fake）
  const hf = detectHeadFake(series, idx, opts);
  if (hf) {
    if (hf.type === 'head_fake_bear' && opts.enabledFlags.head_fake_bear) {
      matches.push(buildMatch('head_fake_bear', hf.evidence));
    } else if (hf.type === 'head_fake_bull' && opts.enabledFlags.head_fake_bull) {
      matches.push(buildMatch('head_fake_bull', hf.evidence));
    }
  }

  matches.sort((a, b) => a.priority - b.priority);

  return {
    primary: matches.length > 0 ? matches[0] : null,
    matches,
    metrics: {
      date: cur.date,
      maPeriod: opts.maPeriod,
      volMult: opts.volMult,
      pctB: round2(cur.pctB),
      bwPct: round2(cur.bw * 100),
      volRatio: volRatio !== null ? round2(volRatio) : null,
      closePos: round2(cur.closePos),
    },
    disclaimer: DISCLAIMER_TEXT,
  };
}

function detectWBottom(series, idx, opts) {
  const cur = series[idx];
  const lookbackStart = Math.max(opts.maPeriod, idx - 35);
  if (idx - lookbackStart < 10) return null;

  // 1. 在回看區間內找左腳 t1（%B 最低點，且必須曾觸破或極近下軌）
  let t1 = -1;
  let minPctB1 = Infinity;
  for (let i = lookbackStart; i <= idx - 6; i++) {
    const p = series[i];
    if (p.pctB === null) continue;
    if (p.pctB < minPctB1) {
      minPctB1 = p.pctB;
      t1 = i;
    }
  }
  if (t1 < 0) return null;
  const b1 = series[t1];
  if (!(b1.pctB <= 0.05 || b1.low <= b1.lower)) return null;

  // 2. 找右腳 t2（距 t1 5~25 交易日，且距今日不超過 maxLagDays）
  const t2Start = t1 + 5;
  const t2End = Math.min(idx - 1, t1 + 25);
  if (t2Start > t2End) return null;

  let t2 = -1;
  let minClose2 = Infinity;
  for (let i = t2Start; i <= t2End; i++) {
    const p = series[i];
    if (p.pctB === null) continue;
    if (p.close < minClose2) {
      minClose2 = p.close;
      t2 = i;
    }
  }
  if (t2 < 0 || (idx - t2) > opts.maxLagDays) return null;
  const b2 = series[t2];

  // 右腳位階必須嚴格高於左腳且仍在相對低位，且未再深破下軌
  if (!(b2.pctB > b1.pctB && b2.pctB <= 0.35 && b2.low >= b2.lower * 0.99)) {
    return null;
  }

  // 3. 找兩腳間最高收盤日 tm（頸線）
  let tm = -1;
  let neckClose = -Infinity;
  for (let i = t1 + 1; i < t2; i++) {
    if (series[i].close > neckClose) {
      neckClose = series[i].close;
      tm = i;
    }
  }
  if (tm < 0) return null;

  // 頸線反彈幅度至少 2%，避免橫盤雜訊誤判為 W 底
  if ((neckClose - b1.close) / b1.close < 0.02) return null;

  // 4. 當日確認站上頸線（且前一日尚未連續多日大幅遠離，確保為有效突破／確認期）
  if (!(cur.close >= neckClose && cur.close > cur.open)) return null;

  // 5. 量能確認（可切換供 A/B 回測）：右腳量縮或當日突破放量
  const volShrankAtT2 = Number.isFinite(b2.volume) && Number.isFinite(b1.volume) && b2.volume < b1.volume;
  const breakoutVolOk = Number.isFinite(cur.volume) && Number.isFinite(cur.vma) && cur.vma > 0 && cur.volume >= cur.vma * 1.2;
  if (opts.useVolumeFilterForB && !(volShrankAtT2 || breakoutVolOk)) {
    return null;
  }

  return {
    leftDate: b1.date,
    leftPctB: round2(b1.pctB),
    rightDate: b2.date,
    rightPctB: round2(b2.pctB),
    necklineDate: series[tm].date,
    necklineClose: round2(neckClose),
    lagDays: idx - t2,
    volShrankAtT2,
    breakoutVolOk,
  };
}

function detectMTop(series, idx, opts) {
  const cur = series[idx];
  const lookbackStart = Math.max(opts.maPeriod, idx - 35);
  if (idx - lookbackStart < 10) return null;

  // 1. 排除已跌入極端超賣區（Stage 2 校準：避免低檔追空反彈）
  if (cur.pctB < 0.15) return null;

  // 2. 找左頭 t1（%B 最高點，且曾觸破或極近上軌）
  let t1 = -1;
  let maxPctB1 = -Infinity;
  for (let i = lookbackStart; i <= idx - 6; i++) {
    const p = series[i];
    if (p.pctB === null) continue;
    if (p.pctB > maxPctB1) {
      maxPctB1 = p.pctB;
      t1 = i;
    }
  }
  if (t1 < 0) return null;
  const b1 = series[t1];
  if (!(b1.pctB >= 0.95 || b1.high >= b1.upper)) return null;

  // 3. 找右頭 t2（距 t1 5~25 交易日，且距今日不超過 maxLagDays）
  const t2Start = t1 + 5;
  const t2End = Math.min(idx - 1, t1 + 25);
  if (t2Start > t2End) return null;

  let t2 = -1;
  let maxClose2 = -Infinity;
  for (let i = t2Start; i <= t2End; i++) {
    const p = series[i];
    if (p.pctB === null) continue;
    if (p.close > maxClose2) {
      maxClose2 = p.close;
      t2 = i;
    }
  }
  if (t2 < 0 || (idx - t2) > opts.maxLagDays) return null;
  const b2 = series[t2];

  // 右頭動能必須低於左頭且仍在相對高位，未強勢衝破上軌
  if (!(b2.pctB < b1.pctB && b2.pctB >= 0.65 && b2.high <= b2.upper * 1.01)) {
    return null;
  }

  // 4. 找兩頭間最低收盤日 tm（頸線）
  let tm = -1;
  let neckClose = Infinity;
  for (let i = t1 + 1; i < t2; i++) {
    if (series[i].close < neckClose) {
      neckClose = series[i].close;
      tm = i;
    }
  }
  if (tm < 0) return null;

  // 頸線回檔幅度至少 2%
  if ((b1.close - neckClose) / b1.close < 0.02) return null;

  // 5. 當日確認跌破頸線且收黑
  if (!(cur.close <= neckClose && cur.close < cur.open)) return null;

  // 6. 量能確認（可切換供 A/B 回測）：右頭量縮或跌破頸線日放量
  const volShrankAtT2 = Number.isFinite(b2.volume) && Number.isFinite(b1.volume) && b2.volume < b1.volume;
  const breakdownVolOk = Number.isFinite(cur.volume) && Number.isFinite(cur.vma) && cur.vma > 0 && cur.volume >= cur.vma * 1.2;
  if (opts.useVolumeFilterForB && !(volShrankAtT2 || breakdownVolOk)) {
    return null;
  }

  return {
    leftDate: b1.date,
    leftPctB: round2(b1.pctB),
    rightDate: b2.date,
    rightPctB: round2(b2.pctB),
    necklineDate: series[tm].date,
    necklineClose: round2(neckClose),
    lagDays: idx - t2,
    volShrankAtT2,
    breakdownVolOk,
  };
}

function detectHeadFake(series, idx, opts) {
  const cur = series[idx];
  const start = Math.max(opts.maPeriod, idx - 5);
  if (idx - start < 1 || cur.sMid === null) return null;

  // 前 1~5 日必須存在「真縮口」
  let hadTrueSqueeze = false;
  let minBw = Infinity;
  for (let i = start; i < idx; i++) {
    if (series[i].bw !== null && series[i].bw <= opts.squeezeBwMax) {
      hadTrueSqueeze = true;
      if (series[i].bw < minBw) minBw = series[i].bw;
    }
  }
  if (!hadTrueSqueeze) return null;

  // 縮口假突破（誘多轉空）：前 1~5 日曾觸破上軌，當日反手跌至 %B <= 0.35 且中軌斜率 <= 0
  if (cur.pctB <= 0.35 && cur.sMid <= 0) {
    let fakeDay = null;
    for (let i = idx - 1; i >= start; i--) {
      const p = series[i];
      if (p.high >= p.upper || p.pctB >= 0.95) {
        fakeDay = p;
        break;
      }
    }
    if (fakeDay) {
      const fakeVolWeak = Number.isFinite(fakeDay.volume) && Number.isFinite(fakeDay.vma) && fakeDay.vma > 0
        ? fakeDay.volume < fakeDay.vma
        : false;
      const revVolStrong = Number.isFinite(cur.volume) && Number.isFinite(cur.vma) && cur.vma > 0
        ? cur.volume >= cur.vma * 1.2
        : false;
      if (!opts.useVolumeFilterForB || (fakeVolWeak && revVolStrong)) {
        return {
          type: 'head_fake_bear',
          evidence: {
            squeezeMinBwPct: round2(minBw * 100),
            fakeBreakDate: fakeDay.date,
            fakeVolWeak,
            revVolStrong,
            curPctB: round2(cur.pctB),
          },
        };
      }
    }
  }

  // 縮口假跌破（誘空轉多）：前 1~5 日曾觸破下軌，當日反手站上 %B >= 0.65 且中軌斜率 >= 0
  if (cur.pctB >= 0.65 && cur.sMid >= 0) {
    let fakeDay = null;
    for (let i = idx - 1; i >= start; i--) {
      const p = series[i];
      if (p.low <= p.lower || p.pctB <= 0.05) {
        fakeDay = p;
        break;
      }
    }
    if (fakeDay) {
      const fakeVolWeak = Number.isFinite(fakeDay.volume) && Number.isFinite(fakeDay.vma) && fakeDay.vma > 0
        ? fakeDay.volume < fakeDay.vma
        : false;
      const revVolStrong = Number.isFinite(cur.volume) && Number.isFinite(cur.vma) && cur.vma > 0
        ? cur.volume >= cur.vma * 1.2
        : false;
      if (!opts.useVolumeFilterForB || (fakeVolWeak && revVolStrong)) {
        return {
          type: 'head_fake_bull',
          evidence: {
            squeezeMinBwPct: round2(minBw * 100),
            fakeBreakDate: fakeDay.date,
            fakeVolWeak,
            revVolStrong,
            curPctB: round2(cur.pctB),
          },
        };
      }
    }
  }

  return null;
}

function buildMatch(id, evidence) {
  const meta = SUB_SIGNAL_META[id];
  return {
    id: meta.id,
    label: meta.label,
    category: meta.category,
    bias: meta.bias,
    priority: meta.priority,
    note: meta.note,
    evidence,
  };
}

function minCloseInRange(series, fromIdx, toIdx) {
  let m = Infinity;
  for (let i = fromIdx; i <= toIdx; i++) {
    if (series[i].close < m) m = series[i].close;
  }
  return Number.isFinite(m) ? m : null;
}

function clampInt(val, min, max) {
  const n = Math.round(Number(val));
  if (!Number.isFinite(n)) return min;
  return Math.max(min, Math.min(max, n));
}

function round2(v) {
  return Math.round(v * 100) / 100;
}