/* 公開快照：一輪一個 KV 值，逐項核對時間不隨心跳續命。
   協調器使用 SQLite Durable Object 的小型計數器，不用 KV 寫計數器。 */
export const BUNDLE_KEY = 'snapshot:bundle:v2';
export const SNAP_FRESH_MS = 12 * 60_000;
export const WRITE_SLOT_MS = 5 * 60_000;
export const DAILY_WRITE_LIMIT = 450;
export const SNAPPED = new Set(['apiGetDashboard', 'apiListMailDates', 'apiGetMailContent',
  'apiListRecordDates', 'apiGetHoldingsTracker', 'apiGetPerformanceSeries']);
const bundleMemo = new WeakMap();

function validBundle(v) {
  return v?.version === 2 && v.entries && typeof v.entries === 'object' && !Array.isArray(v.entries);
}
function usable(payload) {
  if (!payload?.ok || payload.result == null) return false;
  const r = payload.result;
  return Array.isArray(r) ? r.length > 0 : typeof r === 'object' ? Object.keys(r).length > 0 : true;
}
async function digest(method, payload) {
  const content = method === 'apiGetDashboard' && payload?.result
    ? {...payload, result: {...payload.result, updatedAt: undefined}} : payload;
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(content)));
  return Array.from(new Uint8Array(bytes).slice(0, 12), b => b.toString(16).padStart(2, '0')).join('');
}

export async function loadBundle(kv, fresh = false) {
  if (!kv) return null;
  // 同一執行個體短期共用整包，並合併同時到達的不同方法讀取；跨執行個體仍由 KV/邊緣快取供應。
  const hit = bundleMemo.get(kv);
  if (!fresh && hit?.pending) return hit.pending;
  if (!fresh && hit && Date.now() - hit.at < (hit.value ? 15_000 : 5_000)) return hit.value;
  const entry = {at: 0, value: null, pending: null};
  entry.pending = kv.get(BUNDLE_KEY, 'json').then(value => {
    entry.value = validBundle(value) ? value : null;
    entry.at = Date.now();
    return entry.value;
  }).catch(() => { entry.at = Date.now(); return null; }).finally(() => { entry.pending = null; });
  bundleMemo.set(kv, entry);
  return entry.pending;
}

export async function readSnapshot(env, key) {
  if (!SNAPPED.has(key.split(':')[0])) return null;
  const bundle = await loadBundle(env.SNAP);
  const entry = bundle?.entries[key];
  const now = Date.now();
  if (!entry || !usable(entry.payload) || !Number.isFinite(entry.at) || !Number.isFinite(entry.validatedAt) ||
      entry.validatedAt > now + 60_000 || now - entry.validatedAt >= SNAP_FRESH_MS) return null;
  return {payload: entry.payload, at: entry.at, validatedAt: entry.validatedAt,
    validUntil: entry.validatedAt + SNAP_FRESH_MS};
}

/* v243 個股警示看板（管理者 2026/12/04 規格：盤中每 5 分鐘更新，首頁個股卡片代號右邊標爆量／跳空）。
   跟著同一輪快照寫進同一個 KV 值，不增加 KV 寫入次數。
   基準（盤後日K）向 Apps Script 取，同一天最多約每 3 小時一次；報價只在台北平日 08:55–13:50 直接問 MIS，
   上市、上櫃各一個頻道、每次 100 個頻道，追蹤名單約 250 檔只要 3 次請求。
   沒成交價的列（z 為 -）沿用上一輪的成交價，開高低與累計量照新的；拿不到就保留上一輪，不清空。 */
export const ALERT_BASE_MS = 3 * 3600_000;
export const ALERT_RETRY_MS = 60 * 60_000;
const MIS_URL = 'https://mis.twse.com.tw/stock/api/getStockInfo.jsp';
export function taipeiClock(now = Date.now()) {
  const t = new Date(now + 8 * 3600_000);
  const p = n => String(n).padStart(2, '0');
  return {day: t.getUTCFullYear() + '/' + p(t.getUTCMonth() + 1) + '/' + p(t.getUTCDate()),
    hm: t.getUTCHours() * 100 + t.getUTCMinutes(), dow: t.getUTCDay()};
}
export function inQuoteWindow(now = Date.now()) {
  const c = taipeiClock(now);
  return c.dow >= 1 && c.dow <= 5 && c.hm >= 855 && c.hm <= 1350;
}
const num = v => { const n = Number.parseFloat(v); return Number.isFinite(n) && n > 0 ? n : null; };
export function misQuote(m, prev) {
  const date = String(m.d || '').replace(/^(\d{4})(\d{2})(\d{2})$/, '$1/$2/$3');
  const time = String(m.t || '');
  if (!/^\d{4}\/\d{2}\/\d{2}$/.test(date) || !/^\d{2}:\d{2}:\d{2}$/.test(time)) return null;
  const sameDay = prev && prev.date === date;
  const last = num(m.z) ?? (sameDay ? prev.last : null);
  const q = {last, prevClose: num(m.y), open: num(m.o), high: num(m.h), low: num(m.l),
    volume: Number.parseFloat(m.v) || 0, date, time: date.slice(5).replace('/', '-') + ' ' + time.slice(0, 5),
    stamp: date + ' ' + time, source: 'MIS（Worker 每 5 分鐘）'};
  if (!q.last || !q.prevClose) return null;
  return q;
}
export async function buildAlertBoard(env, callBackend, old, fetcher = fetch, now = Date.now()) {
  const board = {base: old?.base || null, quotes: {...(old?.quotes || {})}, quotesAt: old?.quotesAt || null,
    baseFailedAt: old?.baseFailedAt || null, report: {}};
  const clock = taipeiClock(now);
  const due = !board.base || board.base.day !== clock.day || now - Date.parse(board.base.at || 0) > ALERT_BASE_MS;
  // 基準取不到（例如 Apps Script 原部署還沒有這個方法）時退避 ALERT_RETRY_MS，不在每個五分鐘時槽重打後端。
  const backoff = board.baseFailedAt && now - Date.parse(board.baseFailedAt) < ALERT_RETRY_MS;
  if (due && backoff) board.report.base = 'backoff';
  else if (due) {
    try {
      const out = await callBackend(env, {method: 'apiGetAlertBase', args: []}, true);
      const base = out?.payload?.ok ? out.payload.result : null;
      if (base && base.codes && Object.keys(base.codes).length) { board.base = base; board.baseFailedAt = null; board.report.base = 'refreshed'; }
      else { board.baseFailedAt = new Date(now).toISOString(); board.report.base = 'failed:' + (out?.payload?.error || 'empty'); }
    } catch { board.baseFailedAt = new Date(now).toISOString(); board.report.base = 'exception'; }
  }
  if (!board.base || !inQuoteWindow(now)) { board.report.quotes = 'outside-window'; return board; }
  const channels = [];
  for (const [code, b] of Object.entries(board.base.codes)) {
    if (b.m) channels.push(b.m + '_' + code + '.tw');
    else channels.push('tse_' + code + '.tw', 'otc_' + code + '.tw');
  }
  const batches = [];
  for (let i = 0; i < channels.length; i += 100) batches.push(channels.slice(i, i + 100));
  let got = 0, failed = 0;
  await Promise.all(batches.map(async list => {
    try {
      const r = await fetcher(MIS_URL + '?ex_ch=' + encodeURIComponent(list.join('|')) + '&json=1&delay=0&_=' + now,
        {headers: {Referer: 'https://mis.twse.com.tw/stock/index.jsp', 'User-Agent': 'Mozilla/5.0'}, signal: AbortSignal.timeout(8000)});
      if (r.status !== 200) { failed++; return; }
      const data = JSON.parse(await r.text());
      for (const m of Array.isArray(data.msgArray) ? data.msgArray : []) {
        if (!m || !board.base.codes[m.c]) continue;
        const q = misQuote(m, board.quotes[m.c]);
        if (q) { board.quotes[m.c] = q; got++; }
      }
    } catch { failed++; }
  }));
  if (got) board.quotesAt = new Date(now).toISOString();
  board.report.quotes = got + ' quotes, ' + failed + '/' + batches.length + ' batches failed';
  return board;
}

export async function readAlertBoard(env) {
  const bundle = await loadBundle(env.SNAP);
  const a = bundle?.alerts;
  if (!a?.base) return null;
  return {base: a.base, quotes: a.quotes || {}, quotesAt: a.quotesAt || null};
}

/** v244：布林形態序列（c、w、wk、wh、wl）佔看板大半；不需要時拿掉，爆量／跳空用到的欄位原樣保留。 */
const BOLL_FIELDS = ['c', 'w', 'wk', 'wh', 'wl'];
export function slimAlertBoard(board, withBoll) {
  if (!board?.base?.codes) return board;
  const codes = {};
  for (const [code, b] of Object.entries(board.base.codes)) {
    if (withBoll) { codes[code] = b; continue; }
    const o = {};
    for (const [k, v] of Object.entries(b)) if (!BOLL_FIELDS.includes(k)) o[k] = v;
    codes[code] = o;
  }
  return {...board, base: {...board.base, codes, boll: withBoll && Object.values(board.base.codes).some(b => Array.isArray(b.c))}};
}

export async function buildSnapshotBundle(env, callBackend) {
  if (!env.SNAP) return {skipped: 'no-kv'};
  const old = await loadBundle(env.SNAP, true);
  const entries = {}, report = {};
  let backendKeys = 0;
  const save = async (method, args, payload, validatedAt = Date.now()) => {
    const key = method + ':' + JSON.stringify(args);
    if (!usable(payload)) { report[key] = payload?.error || 'empty'; return null; }
    const hash = await digest(method, payload);
    const previous = old?.entries[key];
    const same = previous?.hash === hash;
    entries[key] = {at: same ? previous.at : Date.now(), validatedAt, hash,
      payload: same ? previous.payload : payload};
    report[key] = same ? 'same' : 'changed';
    return payload.result;
  };
  const take = async (method, args) => {
    backendKeys++;
    const out = await callBackend(env, {method, args}, true);
    return save(method, args, out.payload);
  };
  // Apps Script 的首頁與獨立持股 API 使用同一個 publicTracker_；只在完整可用時衍生，否則照舊單獨查詢。
  let trackerDerived = false;
  for (const [method, args] of [['apiGetDashboard', []], ['apiListRecordDates', []],
    ['apiListMailDates', []], ['apiGetHoldingsTracker', []], ['apiGetPerformanceSeries', []]]) {
    if (method === 'apiGetHoldingsTracker' && trackerDerived) continue;
    try {
      const result = await take(method, args);
      if (method === 'apiGetDashboard' && result?.tracker &&
          Array.isArray(result.tracker.held) && Array.isArray(result.tracker.exited)) {
        await save('apiGetHoldingsTracker', [], {ok: true, result: result.tracker},
          entries['apiGetDashboard:[]'].validatedAt);
        trackerDerived = true;
        report['apiGetHoldingsTracker:[]'] += ':from-dashboard';
      }
      if (method === 'apiListMailDates') {
        const first = Array.isArray(result) && result[0];
        const date = first && (typeof first === 'string' ? first : first.date);
        if (date) await take('apiGetMailContent', [date]);
      }
    } catch { report[method + ':' + JSON.stringify(args)] = 'exception'; }
  }
  // 單鍵暫時失敗只能沿用它上次核對時間，不因其他鍵成功或心跳更新而延長。
  for (const [key, entry] of Object.entries(old?.entries || {})) {
    if (!entries[key] && SNAPPED.has(key.split(':')[0]) && Number.isFinite(entry.validatedAt) &&
        Date.now() - entry.validatedAt < SNAP_FRESH_MS && usable(entry.payload)) {
      entries[key] = entry;
      report[key] = 'recent-on-failure:' + (report[key] || 'unknown');
    }
  }
  let alerts = old?.alerts || null;
  try {
    alerts = await buildAlertBoard(env, callBackend, old?.alerts);
    report['alerts'] = JSON.stringify(alerts.report);
    delete alerts.report;
  } catch { report['alerts'] = 'exception'; }
  const bundle = {version: 2, at: Date.now(), entries, ...(alerts ? {alerts} : {})};
  const encoded = JSON.stringify(bundle);
  // 留足平台25MiB上限餘裕，避免內容暴增時破壞舊快照。
  if (new TextEncoder().encode(encoded).byteLength > 20 * 1024 * 1024) throw new Error('snapshot-bundle-too-large');
  await env.SNAP.put(BUNDLE_KEY, encoded, {expirationTtl: 86400});
  bundleMemo.set(env.SNAP, {at: Date.now(), value: bundle, pending: null});
  return {items: report, kvWrites: 1, kvReads: 1, backendKeys,
    bytes: new TextEncoder().encode(encoded).byteLength};
}

export class SnapshotCoordinator {
  constructor(state, env, callBackend) {
    this.store = state.storage;
    this.env = env;
    this.callBackend = callBackend;
    this.tail = Promise.resolve();
  }
  fetch(request) {
    const run = this.tail.then(() => this.handle(request));
    this.tail = run.catch(() => {});
    return run;
  }
  async handle(request) {
    if (request.method !== 'POST' || new URL(request.url).pathname !== '/refresh') return new Response('not-found', {status: 404});
    if (!this.env.SNAP) return Response.json({skipped: 'no-kv'});
    // admission先落盤；如果執行被砍或KV結果不明，該時槽仍用掉，不盲重試。
    const now = Date.now(), day = new Date(now).toISOString().slice(0, 10), slot = Math.floor(now / WRITE_SLOT_MS);
    const admission = await this.store.transaction(async tx => {
      const saved = await tx.get('budget:v2');
      const previous = saved?.day === day ? saved : {day, used: 0, lastSlot: -1};
      if (slot <= previous.lastSlot) return {skipped: 'already-checked-slot', used: previous.used};
      if (previous.used >= DAILY_WRITE_LIMIT) return {skipped: 'daily-budget', used: previous.used};
      const next = {day, used: previous.used + 1, lastSlot: slot};
      await tx.put('budget:v2', next);
      return next;
    });
    if (admission.skipped) return Response.json(admission);
    try {
      const report = await buildSnapshotBundle(this.env, this.callBackend);
      return Response.json({...report, day, reservedWrites: admission.used});
    } catch {
      return Response.json({error: 'snapshot-refresh-failed', day, reservedWrites: admission.used}, {status: 502});
    }
  }
}
