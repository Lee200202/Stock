/* LINE 管理者模式（2026/11/08 管理者核定）
 *
 * 身分：沿用後台「產生綁定碼」→ 在 LINE 輸入「管理者綁定 123456」（十分鐘有效）確認一次；
 *       之後輸入「管理者登入」切換成管理者、「取消管理者」回到使用者。沒綁定的人打關鍵字只會看到「請先綁定」。
 *       管理者模式不取消任何使用者功能（每日總覽、盤中通知、查詢照舊）。
 * 推送：每日寄信前複核（雲端排程 11:40）寫完紀錄、修正套用結束後，五分鐘排程送兩則：
 *       ① 今日稽核結果（摘要＋每一檔已修改的內容各一張卡）② 待你裁示（每一檔一張卡＋格式說明）；沒有待裁示只送 ①。
 * 裁示：管理者輸入「分類—說明」（可加日期與代號，預設今天）→ 確認卡 → 確認送出 → 寫進複核紀錄「管理者裁示」（待處理）
 *       → 呼叫雲端排程「盤勢有據 管理者裁示」的 API 觸發 → 雲端依原稿寫來源核對修正計畫、推 claude/line-ruling-日期-時間
 *       → GitHub line-ruling-apply.yml 套用、讀回、刷新網站、標「已完成／失敗」→ 這裡五分鐘內回報到 LINE。
 * 觸發設定（Script Properties，由擁有者自己貼，程式不讀出、不記錄值）：
 *       CLAUDE_RULING_FIRE_URL   雲端排程 API 觸發的 Fire URL
 *       CLAUDE_RULING_FIRE_TOKEN 同一個排程的 API token
 * 說明書：docs/雲端排程/雲端排程總覽.md 第三個排程、docs/stock-skills/skills/stock-cloud-sync/references/cloud-sync.md
 */

var LINE_ADMIN_RULE_TAB_ = '管理者裁示';
var LINE_ADMIN_RULE_COLS_ = ['建立時間', '裁示ID', '日期', '代號', '名稱', '裁示分類', '管理者說明', '來源', '管理者', '狀態',
  '分支', '結果', '更新時間', 'LINE回報'];
var LINE_ADMIN_CATS_ = ['會員持股', '觀望注意', '觀望不碰', '買入', '賣出', '不列'];
var LINE_ADMIN_CAT_ALIAS_ = { '持股': '會員持股', '注意': '觀望注意', '不碰': '觀望不碰', '買進': '買入', '賣掉': '賣出',
  '刪除': '不列', '移除': '不列', '不列入': '不列' };
var LINE_ADMIN_CAT_COLOR_ = { '會員持股': '#4A4FA3', '觀望注意': '#1F6F8B', '觀望不碰': '#8A6410', '買入': '#B4342C', '賣出': '#1E7B4F', '不列': '#8A958F', '指示': '#0A4A3C' };
var LINE_ADMIN_DAYS_BACK_ = 30;          // 與 line-ruling-apply.yml 的期限相同
var LINE_ADMIN_ITEM_BUBBLES_ = 10;       // 一則最多 12 張：摘要／格式一張＋十張＋「還有幾項」一張
var LINE_ADMIN_CTX_ = false;             // 這一個事件的發送者是不是開著管理者模式（決定快速回覆按鈕）
var LINE_ADMIN_FIRE_GAP_MS_ = 15 * 60 * 1000;

/* ---------------- 身分與模式 ---------------- */
function lineAdminUids_(force) {
  var cache = CacheService.getScriptCache();
  if (!force) { var hit = cache.get('line_admin_uids'); if (hit !== null) { return hit ? hit.split(',') : []; } }
  var uids = lineSubsRead_().rows.filter(function (s) { return s.tester && s.adminMode && s.friend !== 'blocked'; })
    .map(function (s) { return s.uid; });
  cache.put('line_admin_uids', uids.join(','), 600);
  return uids;
}
/** 2026/12/09：會收管理者通知的管理者（開著管理者模式、沒有暫停通知）。推播前的「有沒有管理者」都看這一支。 */
function lineAdminPushUids_() {
  var all = lineAdminUids_();
  if (!all.length) { return all; }
  var cache = CacheService.getScriptCache(), hit = cache.get('line_admin_muted'), muted;
  if (hit !== null) { muted = hit ? hit.split(',') : []; }
  else {
    try { muted = lineSubsRead_().rows.filter(function (s) { return s.tester && s.adminMute; }).map(function (s) { return s.uid; }); } catch (e) { muted = []; }
    cache.put('line_admin_muted', muted.join(','), 600);
  }
  return all.filter(function (u) { return muted.indexOf(u) < 0; });
}
/* ---------------- 管理者暫停通知（2026/12/09 管理者） ----------------
   兩位管理者時，每日稽核卡、待裁示、問題、裁示進度兩人都收，訊息量很快到 LINE 月額度。管理者可以說「暫停通知」：
   身分仍是管理者（選單六個功能按了照常回覆），但不收任何主動推送的管理者訊息（事故通知、換卷通知也不收，12/09 晚管理者），
   和一般使用者一樣只收使用者端的每日整理。
   暫停時不能裁示（進度與結果靠通知回報），要先「開啟通知」。兩位都暫停時，待裁示與問題留在複核紀錄，
   誰先開啟通知就在回覆裡一起送出。後台訂閱者與這裡的回覆都寫「管理者暫停通知」。 */
var LINE_ADMIN_MUTE_LABEL_ = '管理者暫停通知';
/** 純函式：一句話是不是要暫停（mute）或開啟（unmute）管理者通知；講到每日、盤中、訂閱的是使用者端設定，不算。 */
function lineAdminMuteIntent_(text) {
  var t = String(text || '').replace(/\s+/g, '');
  if (!t || t.length > 30 || /盤中|每日|總覽|整理|簡訊|訂閱|退訂/.test(t)) { return ''; }
  if (!/通知|推播|推送|提醒|訊息|靜音/.test(t)) { return ''; }
  if (/(?:取消|解除|不要|別)(?:暫停|靜音)/.test(t)) { return 'unmute'; }
  var off = /關閉|關掉|關了|暫停|停止|停掉|先停|不要|別再|不用|不想|取消|靜音|安靜|太多|少傳|先不/.test(t);
  var on = /開啟|打開|開回|恢復|重新開|繼續|重啟|再開|要收|收回來/.test(t);
  if (off && !on) { return 'mute'; }
  if (on && !off) { return 'unmute'; }
  return '';
}
function lineAdminMuted_(uid, ch) {
  var s = lineFindSub_(uid, ch);
  return !!(s && s.tester && s.adminMute);
}
function lineAdminMuteReply_(uid, ch, mute) {
  var s = lineUpsertSub_(uid, ch, function (x) { if (x.tester) { x.adminMute = !!mute; } x.lastSeen = lineNow_(); }).sub;
  CacheService.getScriptCache().remove('line_admin_muted');
  lineAdminUids_(true);
  if (mute) {
    return [lineText_('已改為「' + LINE_ADMIN_MUTE_LABEL_ + '」。你仍是管理者，可以查今日稽核、待裁示；' +
      '不會再收到任何主動推送的管理者訊息（每日稽核卡、待裁示、管理者問題、裁示進度、事故通知）；選單功能按了照常回覆。使用者端的每日整理照常收到。' +
      '要裁示或恢復，輸入「開啟通知」。')];
  }
  var out = [lineText_('已開啟管理者通知，之後的每日稽核卡、待裁示與問題會照常推給你，也可以裁示了。' +
    (s.adminMode ? '' : '（目前是使用者模式；輸入「管理者登入」才會收到。）'))];
  // 暫停期間（尤其兩位都暫停時）留下的待裁示與問題，在這則回覆裡一起送（回覆不佔推播額度）
  try {
    // 待回答的問題＋最近一次複核的待裁示（今天沒有複核就看最近一次）
    var pending = typeof lineAdminPendingReply_ === 'function' ? lineAdminPendingReply_('') : [];
    (pending || []).forEach(function (m) { if (m && m.type === 'flex') { out.push(m); } });
  } catch (e) { Logger.log('開啟通知後補送待處理失敗：' + e); }
  return out.slice(0, 5);
}
/** 暫停通知時擋下裁示類的動作（查詢照常）；沒擋回 null。 */
function lineAdminMutedBlock_(uid, ch, act) {
  if (!/^(?:adminrule|adminfree|rulepick|ruleok|qpick|qcustom|chatok|chatsend)$/.test(String(act && act.a || ''))) { return null; }
  if (!lineAdminMuted_(uid, ch)) { return null; }
  return [lineText_('你目前是「' + LINE_ADMIN_MUTE_LABEL_ + '」，裁示要先開啟通知（進度與結果靠通知回報）。輸入「開啟通知」後再送一次。')];
}
function lineAdminActive_(uid) {
  try { return !!uid && lineAdminUids_().indexOf(uid) >= 0; } catch (e) { return false; }
}
function lineAdminSetMode_(uid, ch, on) {
  var r = lineUpsertSub_(uid, ch, function (s) { s.adminMode = !!on && s.tester; s.lastSeen = lineNow_(); });
  lineAdminUids_(true);
  return r.sub;
}
function lineAdminOnReply_(uid, ch) {
  var s = lineFindSub_(uid, ch);
  if (!s.tester) { return lineAdminDeny_(uid, ch); }   // 2026/11/11：使用者端不透露管理者功能與綁定方式
  lineAdminSetMode_(uid, ch, true);
  LINE_ADMIN_CTX_ = true;
  lineAdminMenuLink_(uid, true);   // 下方圖文選單換成管理者版
  return [lineAdminHomeFlex_(true)];
}
function lineAdminOffReply_(uid, ch) {
  var s = lineFindSub_(uid, ch);
  if (s.tester && s.adminMode) { lineAdminSetMode_(uid, ch, false); }
  LINE_ADMIN_CTX_ = false;
  lineAdminMenuLink_(uid, false);  // 回到全體預設的使用者選單
  return [lineAdminExitFlex_()];
}
function lineAdminQuick_() {
  return [linePb_('今日稽核', 'a=adminreview', '今日稽核'), linePb_('待裁示', 'a=adminpending', '待裁示'),
          linePb_('裁示進度', 'a=adminprogress', '裁示進度'),
          linePb_('裁示格式', 'a=adminformat', '裁示格式'), linePb_('今日整理', 'a=today', '今日整理'),
          linePb_('查個股', 'a=askstock', '查個股', { inputOption: 'openKeyboard' }), lineMsg_('回到使用者', '取消管理者')];
}

/* ---------------- 管理者圖文選單（2026/11/11 管理者） ---------------- */
// 進入管理者模式後，畫面下方的圖文選單直接換成管理者版（只連結到這個帳號）；輸入「取消管理者」才解除，回到全體預設的使用者選單。
// 圖片放在公開 repo（line-webhook/static/richmenu-admin.png，scripts/make_line_richmenu.py 產生），從 GitHub 讀，不必重新部署轉送服務。
var LINE_ADMIN_MENU_ = { name: 'zz-admin-v1', image: 'richmenu-admin.png',
  sha256: '806728d2ee5bd357b1913a93526712ce3833742ffa52db2be77d77f22dcded24',
  url: 'https://raw.githubusercontent.com/Lee200202/Stock/main/line-webhook/static/richmenu-admin.png' };
function lineAdminMenuDef_() {
  var W = 2500, TOP = 220, CW = 833, CH = 733;
  var cell = function (i, action) {
    var col = i % 3, row = Math.floor(i / 3);
    return { bounds: { x: col * CW, y: TOP + row * CH, width: col === 2 ? W - 2 * CW : CW, height: CH }, action: action };
  };
  return { size: { width: W, height: 1686 }, selected: true, name: LINE_ADMIN_MENU_.name, chatBarText: '管理者',
    areas: [cell(0, linePb_('今日稽核', 'a=adminreview', '今日稽核')), cell(1, linePb_('待裁示', 'a=adminpending', '待裁示')),
            cell(2, linePb_('裁示進度', 'a=adminprogress', '裁示進度')), cell(3, linePb_('查個股', 'a=askstock', '查個股', { inputOption: 'openKeyboard' })),
            cell(4, linePb_('裁示格式', 'a=adminformat', '裁示格式')), cell(5, { type: 'message', label: '回到使用者', text: '取消管理者' })] };
}
/** 取得（必要時建立）管理者選單的 ID。版本名稱不同就重建。 */
function lineAdminMenuId_() {
  var saved = {};
  try { saved = JSON.parse(lineProp_('LINE_ADMIN_MENU') || '{}'); } catch (e) { saved = {}; }
  if (saved.id && saved.name === LINE_ADMIN_MENU_.name) {
    var chk = lineApi_('get', '/v2/bot/richmenu/' + encodeURIComponent(saved.id));
    if (chk.code === 200) { return saved.id; }
  }
  var img;
  try { img = UrlFetchApp.fetch(LINE_ADMIN_MENU_.url, { muteHttpExceptions: true }); } catch (e) { img = null; }
  if (!img || img.getResponseCode() !== 200) { Logger.log('管理者選單圖片讀不到'); return ''; }
  var bytes = img.getBlob().getBytes();
  if (lineImageSha256_(bytes) !== LINE_ADMIN_MENU_.sha256) { Logger.log('管理者選單圖片版本不符'); return ''; }
  var c = lineApi_('post', '/v2/bot/richmenu', lineAdminMenuDef_());
  if (c.code !== 200 || !c.json || !c.json.richMenuId) { Logger.log('管理者選單建立失敗：' + lineErrText_(c)); return ''; }
  var up = lineApi_('post', '/v2/bot/richmenu/' + c.json.richMenuId + '/content', null, { data: true, bytes: bytes, contentType: 'image/png' });
  if (up.code !== 200) { Logger.log('管理者選單圖片上傳失敗：' + lineErrText_(up)); return ''; }
  if (saved.id && saved.id !== c.json.richMenuId) { lineApi_('delete', '/v2/bot/richmenu/' + encodeURIComponent(saved.id)); }
  lineSetProp_('LINE_ADMIN_MENU', JSON.stringify({ id: c.json.richMenuId, name: LINE_ADMIN_MENU_.name }));
  return c.json.richMenuId;
}
/** on＝true 連結管理者選單到這個帳號；false 解除（回到全體預設的使用者選單）。失敗不影響回覆。 */
function lineAdminMenuLink_(uid, on) {
  if (!uid || !lineProp_('LINE_CHANNEL_ACCESS_TOKEN')) { return false; }
  var cache = CacheService.getScriptCache(), key = 'line_admin_menu_' + uid;
  try {
    if (!on) { lineApi_('delete', '/v2/bot/user/' + encodeURIComponent(uid) + '/richmenu'); cache.remove(key); return true; }
    var id = lineAdminMenuId_();
    if (!id) { return false; }
    var r = lineApi_('post', '/v2/bot/user/' + encodeURIComponent(uid) + '/richmenu/' + id);
    if (r.code === 200) { cache.put(key, id, 21600); return true; }
  } catch (e) { Logger.log('管理者選單連結失敗：' + e); }
  return false;
}
/** 已在管理者模式的帳號（例如版本更新前就登入的）第一次互動時補連結；六小時內不重複呼叫。 */
function lineAdminMenuEnsure_(uid) {
  try { if (CacheService.getScriptCache().get('line_admin_menu_' + uid)) { return; } } catch (e) { return; }
  lineAdminMenuLink_(uid, true);
}

/* ---------------- 文字指令 ---------------- */
/** 純函式：一句話是不是「分類—說明」的裁示。回傳 { date, code, name, cat, text } 或 null（不是裁示）。
    格式：〔日期〕〔代號或名稱〕分類—說明；日期可寫 11/06 或 2026/11/06，沒寫就是今天（交給呼叫端補）。 */
function lineAdminParseRuling_(raw) {
  var s = String(raw || '')
    .replace(/[０-９Ａ-Ｚａ-ｚ]/g, function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); })
    .replace(/[／]/g, '/').replace(/　/g, ' ').trim();
  if (s.length < 6 || s.length > 600) { return null; }
  var cats = LINE_ADMIN_CATS_.concat(Object.keys(LINE_ADMIN_CAT_ALIAS_)).sort(function (a, b) { return b.length - a.length; });
  var re = new RegExp('^(?:(?:(\\d{4})[/.-])?(\\d{1,2})[/.-](\\d{1,2})\\s*)?(?:(00\\d{3,4}[A-Z]?|\\d{4,6}[A-Z]?)\\s*)?' +
    '([^\\s0-9—－\\-–─~～:：]{0,12}?)\\s*(' + cats.join('|') + ')\\s*[—－\\-–─~～:：]+\\s*([\\s\\S]+)$', 'i');
  var m = s.match(re);
  if (!m) { return null; }
  var text = m[7].trim();
  if (text.replace(/\s/g, '').length < 4) { return null; }
  var name = String(m[5] || '').trim();
  if (name && /^(?:裁示|改成|改為|應為|請改|分類)$/.test(name)) { name = ''; }
  return { year: m[1] ? Number(m[1]) : 0, month: m[2] ? Number(m[2]) : 0, day: m[3] ? Number(m[3]) : 0,
           code: m[4] ? m[4].toUpperCase() : '', name: name, cat: LINE_ADMIN_CAT_ALIAS_[m[6]] || m[6], text: text };
}
/** 純函式（v220，2026/11/09 管理者：「勤誠需是買進或會員持股，應根據簡訊方向判定，請稍作調整」被當成查個股）：
    管理者用一般句子下的裁示。要有分類詞，也要有裁示語氣（應、需、改、調整、判定…）；問句不算。
    回傳 { year, month, day, code, lead, cats: [...], notice, text } 或 null。股票由呼叫端解析（lead 是分類詞前面那段）。 */
function lineAdminLooseRuling_(raw) {
  var s = String(raw || '')
    .replace(/[０-９Ａ-Ｚａ-ｚ]/g, function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); })
    .replace(/[／]/g, '/').replace(/　/g, ' ').trim();
  var flat = s.replace(/\s+/g, '');
  if (flat.length < 8 || flat.length > 600) { return null; }
  if (/(?:嗎|呢|\?|？)[。！!]*$/.test(flat) || /(?:能不能|可不可以|該不該|要不要|會不會|是不是|是否|請問)/.test(flat)) { return null; }
  if (!/(?:應|需|須|必須|改|調整|判定|判斷|列為|列成|列入|歸為|歸類|分類|裁示|修正|更正|才對|依照|根據)/.test(flat)) { return null; }
  var words = LINE_ADMIN_CATS_.concat(Object.keys(LINE_ADMIN_CAT_ALIAS_)).sort(function (a, b) { return b.length - a.length; });
  var found = [], taken = [];
  words.forEach(function (w) {
    var at = flat.indexOf(w);
    while (at >= 0) {
      var end = at + w.length;
      if (!taken.some(function (t) { return at < t[1] && end > t[0]; })) { taken.push([at, end]); found.push({ at: at, cat: LINE_ADMIN_CAT_ALIAS_[w] || w }); }
      at = flat.indexOf(w, end);
    }
  });
  if (!found.length) { return null; }
  found.sort(function (a, b) { return a.at - b.at; });
  var cats = [];
  found.forEach(function (f) { if (cats.indexOf(f.cat) < 0) { cats.push(f.cat); } });
  // 日期與代號在保留空白的句子裡找（「11/06 3008」去掉空白會黏成 11/063008）
  var spaced = s.replace(/\s+/g, ' '), dm = spaced.match(/(?:(\d{4})[/.-])?(\d{1,2})[/.-](\d{1,2})(?![\d元點])/);
  var rest = dm ? spaced.replace(dm[0], ' ') : spaced;
  var cm = rest.match(/(?:^|[^\d.])(00\d{3,4}[A-Z]?|\d{4,6}[A-Z]?)(?![\d.]|\s*元|\s*點|\s*張)/i);
  var cue = flat.search(/(?:應|需|須|必須|要|改|調整|判定|判斷|列為|列成|列入|歸為|歸類|分類|裁示|修正|更正|依照|根據)/);
  var lead = flat.slice(0, Math.min(found[0].at, cue < 0 ? flat.length : cue))
    .replace(dm ? dm[0].replace(/\s+/g, '') : '', '').replace(cm ? cm[1] : '', '').replace(/[，。、；：,.;:\s—－\-–─~～]+/g, '')
    .replace(/(?:的|之).*$/, '');
  return { year: dm && dm[1] ? Number(dm[1]) : 0, month: dm ? Number(dm[2]) : 0, day: dm ? Number(dm[3]) : 0,
           code: cm ? cm[1].toUpperCase() : '', lead: lead.length >= 2 && lead.length <= 12 ? lead : '',
           cats: cats, notice: /(?:簡訊|通知|訊息)/.test(flat), text: s };
}
/** 純函式：補上年份並檢查期限。today 'yyyy/MM/dd'。回傳 { date } 或 { error }。 */
function lineAdminRuleDate_(rule, today) {
  if (!rule.month) { return { date: today }; }
  var ty = Number(today.slice(0, 4)), y = rule.year || ty;
  var pad = function (n) { return ('0' + n).slice(-2); };
  var date = y + '/' + pad(rule.month) + '/' + pad(rule.day);
  if (!rule.year && date > today) { date = (ty - 1) + '/' + pad(rule.month) + '/' + pad(rule.day); }
  // 用 UTC 算日期，不受執行環境時區影響（測試機在 UTC 時 10/01 會被算成 9/30）
  var d = new Date(Date.UTC(Number(date.slice(0, 4)), rule.month - 1, rule.day)), t = new Date(Date.UTC(ty, Number(today.slice(5, 7)) - 1, Number(today.slice(8, 10))));
  if (isNaN(d.getTime()) || d.getUTCMonth() + 1 !== rule.month) { return { error: '日期看不懂：' + rule.month + '/' + rule.day }; }
  if (d > t) { return { error: '不能裁示未來的日期（' + date + '）。' }; }
  if ((t - d) / 86400000 > LINE_ADMIN_DAYS_BACK_) { return { error: '只能裁示最近 ' + LINE_ADMIN_DAYS_BACK_ + ' 天（' + date + ' 太早）。' }; }
  return { date: date };
}

/* ---------------- 複核紀錄 ---------------- */
function lineAdminBook_() { return typeof dailyReviewBook_ === 'function' ? dailyReviewBook_() : null; }
function lineAdminRuleSheet_(book) {
  var sh = book.getSheetByName(LINE_ADMIN_RULE_TAB_);
  if (!sh) {
    sh = book.insertSheet(LINE_ADMIN_RULE_TAB_);
    sh.getRange(1, 1, 1, LINE_ADMIN_RULE_COLS_.length).setValues([LINE_ADMIN_RULE_COLS_]).setFontWeight('bold').setBackground('#DDE7F0');
    sh.setFrozenRows(1);
  }
  return sh;
}
function lineAdminReadTab_(book, name, day) {
  var sh = book.getSheetByName(name);
  if (!sh || sh.getLastRow() < 2) { return []; }
  var v = sh.getRange(1, 1, sh.getLastRow(), sh.getLastColumn()).getDisplayValues();
  return v.slice(1).map(function (r, i) {
    var o = { _row: i + 2 };
    v[0].forEach(function (h, j) { o[String(h).trim()] = r[j]; });
    o['日期'] = String(o['日期'] || '').trim().replace(/-/g, '/');
    return o;
  }).filter(function (o) { return !day || o['日期'] === day; });
}
/** 某天（預設今天；今天還沒有就用最近一次）的每日摘要與差異明細。 */
function lineAdminReviewData_(day, latestIfMissing) {
  var book = lineAdminBook_();
  if (!book) { return null; }
  var sums = lineAdminReadTab_(book, '每日摘要', '');
  var summary = sums.filter(function (o) { return o['日期'] === day; }).pop();
  // 隨時查看（「今日稽核」「待裁示」）：今天沒有或今天沒跑（週末、休市、無影片）就看最近一次真的有複核的那天
  if (latestIfMissing && (!summary || String(summary['狀態'] || '').trim() === '未執行')) {
    var ran = sums.filter(function (o) { return String(o['狀態'] || '').trim() !== '未執行'; });
    if (ran.length) { summary = ran[ran.length - 1]; day = summary['日期']; }
  }
  if (!summary) { return null; }
  var screen = [];
  try { screen = lineAdminReadTab_(book, '畫面辨識', '').filter(function (r) { return lineFmtDay_(r['日期']) === lineFmtDay_(day); }); } catch (e) { screen = []; }
  return { day: day, summary: summary, rows: lineAdminReadTab_(book, '差異明細', day), screen: screen, url: book.getUrl() };
}
function lineAdminPendingRows_(rows) {
  return (rows || []).filter(function (r) { return r['嚴重度'] === '待確認' && r['處理'] !== '已修正'; });
}

/* ---------------- 卡片（純函式，可離線測） ---------------- */
/* 2026/11/11（管理者）：卡片內文完整呈現，不再用「…」截斷；只有通知預覽與狀態標籤保留長度上限。 */
var LINE_ADMIN_FULL_ = 1500;
/** 管理者卡片一律用最寬的 giga 尺寸，長內容往下排完整顯示。 */
function lineAdminBubble_(header, body, buttons) { var b = fxBubble_(header, body, buttons); b.size = 'giga'; return b; }
function lineAdminCut_(s, n) { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; }
function lineAdminName_(r) { return (r['名稱'] || '') + (r['代號'] ? ' ' + r['代號'] : ''); }
function lineAdminLine_(label, value) {
  return value ? fxBox_('vertical', [fxText_(label, { size: 'xxs', color: LINE_C_.muted }), fxText_(value, { size: 'sm', color: LINE_C_.ink })]) : null;
}
function lineAdminChip_(text, color) {
  return fxBox_('vertical', [fxText_(text, { size: 'xs', color: LINE_C_.white, weight: 'bold', align: 'center' })],
    { backgroundColor: color || LINE_C_.accent, cornerRadius: '999px', paddingAll: '4px', paddingStart: '10px', paddingEnd: '10px', flex: 0 });
}
function lineAdminFormatLines_() {
  // 2026/11/10 管理者：裁示格式以「股票 分類—說明」為主（股票寫名稱或代號都可以）。
  return [
    fxText_('格式：股票 分類—說明', { size: 'md', weight: 'bold', color: LINE_C_.ink }),
    fxText_('先寫股票（名稱或代號），再寫正確分類，「—」後面寫說明。沒寫日期就是今天；要改別天，在最前面加日期。', { size: 'sm', color: LINE_C_.ink, margin: 'sm' }),
    fxBox_('vertical', [
      fxText_('勤誠 買入—簡訊明寫請買進，依簡訊方向判定', { size: 'sm', color: LINE_C_.ink }),
      fxText_('2330 會員持股—紀錄上還沒出場，持股說明照原稿寫', { size: 'sm', color: LINE_C_.ink, margin: 'sm' }),
      fxText_('11/06 3008 觀望注意—等量縮回穩才買，屬於注意', { size: 'sm', color: LINE_C_.ink, margin: 'sm' }),
      fxText_('鴻海 不列—只是舉例，沒有本股看法', { size: 'sm', color: LINE_C_.ink, margin: 'sm' })
    ], { backgroundColor: LINE_C_.soft, cornerRadius: '12px', paddingAll: '12px', margin: 'md' }),
    fxText_('也可以直接用一句話：「勤誠應依簡訊方向判定，列買入或會員持股」。句子裡要有股票、分類與「應、需、改、判定」這類字；寫到簡訊或通知，雲端會照當天會員通知的方向判定（簡訊優先，買入與會員持股同時成立就兩列都留）。', { size: 'sm', color: LINE_C_.ink, margin: 'md' }),
    fxText_('可用分類：' + LINE_ADMIN_CATS_.join('、'), { size: 'xs', color: LINE_C_.muted, margin: 'md' }),
    fxNote_('先按卡片上的「裁示這一檔」，就只要輸入「分類—說明」。送出前會再給你一張確認卡。')
  ];
}
function lineAdminFormatFlex_() {
  return lineFlex_('裁示格式：股票 分類—說明，例如「勤誠 買入—依簡訊方向判定」。',
    lineAdminBubble_(fxHeader_('管理者・裁示格式', '這樣輸入'), lineAdminFormatLines_(), []));
}
function lineAdminHomeFlex_(justOn) {
  var rows = [['每天複核完成後', '自動收到兩則：今日稽核結果、待你裁示'], ['裁示', '輸入「分類—說明」或直接用一句話說明，確認後雲端改網站；接手、完成都會回報'],
              ['使用者功能照舊', '每日總覽、盤中通知、查個股都不變']];
  return lineFlex_('管理者模式' + (justOn ? '已開啟' : '') + '：今日稽核、待裁示、裁示格式、回到使用者。', lineAdminBubble_(
    fxHeader_('管理者模式', justOn ? '已切換成管理者' : '管理者功能', '#0A4A3C'),
    rows.map(function (r) { return fxBox_('vertical', [fxText_(r[0], { size: 'sm', weight: 'bold', color: LINE_C_.ink }), fxText_(r[1], { size: 'xs', color: LINE_C_.muted })]); })
      .concat([fxNote_('輸入「取消管理者」回到一般使用者。')]),
    [fxBtn_(linePb_('今日稽核結果', 'a=adminreview', '今日稽核')), fxBtn_(linePb_('待裁示', 'a=adminpending', '待裁示'), 'secondary'),
     fxBtn_(linePb_('裁示進度', 'a=adminprogress', '裁示進度'), 'secondary'),
     fxBtn_(linePb_('裁示格式', 'a=adminformat', '裁示格式'), 'secondary'), fxBtn_(lineMsg_('回到使用者', '取消管理者'), 'link')]));
}
function lineAdminExitFlex_() {
  return lineFlex_('已回到使用者模式。輸入「管理者登入」可再切換。', lineAdminBubble_(
    fxHeader_('使用者模式', '已回到一般使用者'),
    [fxText_('管理者的稽核推送與裁示已關閉；每日總覽、盤中通知與查詢照舊。', { size: 'sm', color: LINE_C_.ink }),
     fxNote_('要再切換，輸入「管理者登入」。')],
    [fxBtn_(linePb_('今日整理', 'a=today', '今日整理')), fxBtn_(linePb_('使用說明', 'a=help', '使用說明'), 'secondary')]));
}
function lineAdminItemBubble_(kicker, r, lines, color, buttons) {
  return lineAdminBubble_(fxHeader_(kicker, lineAdminName_(r) || '（未命名）', color),
    [r['差異類型'] ? fxBox_('horizontal', [lineAdminChip_(r['差異類型'], color)]) : null].concat(lines).filter(Boolean), buttons || []);
}
function lineAdminMoreBubble_(n, url) {
  return lineAdminBubble_(fxHeader_('還有', '另外 ' + n + ' 項'), [fxText_('放不下的項目請看完整複核紀錄。', { size: 'sm', color: LINE_C_.ink })],
    url ? [fxBtn_(lineUri_('完整紀錄', url), 'secondary')] : []);
}
/* 2026/11/11（管理者）：四個分級各一個顏色，每一項一張卡（以前只放已修改的，待確認／邊界／複核錯看不出來）。 */
var LINE_ADMIN_SEV_ORDER_ = ['明確錯誤', '待確認', '邊界', '複核錯'];
/* 2026/11/11（管理者）：顏色太多樣，改成紅→綠四段漸層（兩深兩淺）：深紅＝明確錯誤、淺紅＝待確認、淺綠＝邊界、深綠＝複核錯（網站對、複核錯）。 */
var LINE_ADMIN_SCALE_ = { deepRed: '#9B1C1C', red: '#D0645A', green: '#4A9A6A', deepGreen: '#1E5E3E' };
var LINE_ADMIN_SEV_COLOR_ = { '明確錯誤': LINE_ADMIN_SCALE_.deepRed, '待確認': LINE_ADMIN_SCALE_.red, '邊界': LINE_ADMIN_SCALE_.green, '複核錯': LINE_ADMIN_SCALE_.deepGreen };
/** 純函式：這一列現在的處理狀態（卡片標題用）。 */
function lineAdminRowState_(r) {
  if (r['處理'] === '已修正') { return '已修正'; }
  if (r['處理'] === '只記錄') { return '只記錄'; }
  if (r['嚴重度'] === '明確錯誤') { return '修正未完成'; }
  if (r['嚴重度'] === '待確認') { return '待你裁示'; }
  return r['處理'] || '未處理';
}
function lineAdminSevRank_(r) { var k = LINE_ADMIN_SEV_ORDER_.indexOf(r['嚴重度']); return k < 0 ? 9 : k; }
/** 一項一張卡：頂部色條＝分級，標題＝分級・處理狀態。 */
function lineAdminSevBubble_(r, day) {
  var sev = r['嚴重度'] || '其他', color = LINE_ADMIN_SEV_COLOR_[sev] || LINE_ADMIN_SCALE_.green, state = lineAdminRowState_(r);
  var cls = r['網站分類'] && r['複核分類'] && r['網站分類'] !== r['複核分類'] ? r['網站分類'] + ' → ' + r['複核分類'] : (r['複核分類'] || r['網站分類'] || '');
  var open = state === '修正未完成' || state === '待你裁示';
  var code = String(r['代號'] || '').trim();
  var pick = 'a=rulepick&d=' + encodeURIComponent(day) + '&c=' + encodeURIComponent(code) + '&n=' + encodeURIComponent(r['名稱'] || '');
  return lineAdminItemBubble_(sev + '・' + state, r, [
    lineAdminLine_('分類', lineAdminCut_(cls, LINE_ADMIN_FULL_)),
    state === '已修正' ? lineAdminLine_('改成', lineAdminCut_(r['修正後'], LINE_ADMIN_FULL_)) : lineAdminLine_('網站現在', lineAdminCut_(r['修正前'], LINE_ADMIN_FULL_)),
    lineAdminLine_('判斷', lineAdminCut_(r['判斷理由'], LINE_ADMIN_FULL_)),
    lineAdminLine_('原句', r['原文依據'] ? '「' + lineAdminCut_(r['原文依據'], LINE_ADMIN_FULL_) + '」' : '')
  ], color, open && /^\d{4,6}[A-Z]?$/.test(code) ? [fxBtn_(linePb_('裁示這一檔', pick, '裁示 ' + lineAdminName_(r)))] : []);
}
/* ---------------- 直播畫面辨識（2026/11/12 管理者） ---------------- */
/** 純函式：有時間的辨識列（整天一列「無／失敗」的不出卡，放在摘要文字）。 */
function lineAdminScreenRows_(rows) { return (rows || []).filter(function (r) { return String(r['時間'] || '').trim(); }); }
/** 純函式：摘要卡上的一句畫面辨識狀態。 */
function lineAdminScreenNote_(rows) {
  rows = rows || [];
  if (!rows.length) { return ''; }
  var timed = lineAdminScreenRows_(rows), marker = rows.filter(function (r) { return !String(r['時間'] || '').trim(); })[0];
  if (timed.length) { return '畫面辨識 ' + timed.length + ' 處（逐字稿沒講名字、看畫面才知道的股票），往右滑看。'; }
  if (marker && /失敗/.test(marker['狀態'])) { return '畫面辨識沒有完成：' + lineAdminCut_(marker['說明'], LINE_ADMIN_FULL_); }
  return '畫面辨識：今天沒有需要看畫面才知道股名的地方。';
}
/** 一處畫面辨識一張卡：顏色依處理狀態（已上網站／網站已有＝深綠、待核對／不需處理＝淺綠、待你決定或畫面沒顯示＝淺紅）。 */
function lineAdminScreenBubble_(r, day) {
  var st = String(r['狀態'] || '待核對'), sure = String(r['把握'] || '');
  var color = /已上網站|網站已有/.test(st) ? LINE_ADMIN_SCALE_.deepGreen : (/待你決定/.test(st) || sure === '沒有顯示') ? LINE_ADMIN_SCALE_.red : LINE_ADMIN_SCALE_.green;
  var who = [r['畫面股名'], r['代號']].filter(String).join(' ') || '畫面沒有顯示個股';
  return lineAdminBubble_(fxHeader_('畫面辨識・' + st, (r['時間'] || '') + '　' + who, color), [
    lineAdminLine_('主持人說', r['講者原話'] ? '「' + lineAdminCut_(r['講者原話'], LINE_ADMIN_FULL_) + '」' : ''),
    lineAdminLine_('畫面', [sure, r['說明']].filter(String).join('｜')),
    lineAdminLine_('處理', lineAdminCut_(r['處理說明'], LINE_ADMIN_FULL_))
  ].filter(Boolean), /^\d{4,6}$/.test(String(r['代號'] || '')) && /待你決定/.test(st)
    ? [fxBtn_(linePb_('裁示這一檔', 'a=rulepick&d=' + encodeURIComponent(day) + '&c=' + encodeURIComponent(r['代號']) + '&n=' + encodeURIComponent(r['畫面股名'] || ''), '裁示 ' + who))] : []);
}
/** 2026/12/15 管理者：沒有影片的日子，告訴管理者今天為什麼沒有稽核、依據哪一天的哪句話、哪些照常。 */
function lineAdminNoVideoFlex_(md, note) {
  return lineFlex_(md + ' 今天沒有影片，不做稽核', lineAdminBubble_(fxHeader_('管理者・每日稽核', md + ' 今天沒有影片', '#0A4A3C'), [
    fxText_('今天沒有影片，所以不做逐字稿、分類與稽核。', { size: 'sm', weight: 'bold', color: LINE_C_.ink }),
    lineAdminLine_('依據', lineAdminCut_(note, LINE_ADMIN_FULL_)),
    lineAdminLine_('網站', '維持最近一集的分類與說明。'),
    lineAdminLine_('使用者', '今天不會收到每日整理（LINE 與信件都不寄）。'),
    lineAdminLine_('照常進行', '盤中報價、會員通知、持股與績效。臨時開播時流程會自動接上。')
  ].filter(Boolean), []));
}
/** 今天的停播依據：取稿流程寫在「系統狀態」的預告停播／今日無直播；沒有回空字串。 */
function lineAdminNoVideoNote_(rows, today) {
  var hit = (rows || []).filter(function (r) {
    return String(r['時間'] || '').indexOf(today) === 0 && /^(?:預告停播|今日無直播)$/.test(String(r['類別'] || ''));
  }), told = hit.filter(function (r) { return /預告/.test(String(r['說明'] || '')); }).pop();
  if (told) { return String(told['說明']).split(/。(?=\d{2}:\d{2} 已查|20\d{2}\/)/)[0]; }
  return hit.some(function (r) { return r['類別'] === '今日無直播'; }) ? '今日無影片：頻道上沒有今天的節目，也沒有找到事前的請假預告。' : '';
}
/** ① 今日稽核結果。data = { day, summary, rows, url }；only＝只看某一級（「看待確認」）。 */
function lineAdminReviewFlex_(data, only) {
  var s = data.summary || {}, rows = data.rows || [], md = lineMd_(data.day) || data.day;
  var state = String(s['狀態'] || '').trim();
  if (state === '未執行' && /沒有影片|今日無影片/.test(String(s['備註'] || ''))) { return lineAdminNoVideoFlex_(md, String(s['備註'])); }
  if (state === '未執行') {
    return lineFlex_(md + ' 未複核：' + (s['備註'] || ''), lineAdminBubble_(fxHeader_('管理者・每日稽核', md + ' 未複核', '#0A4A3C'),
      [fxText_(s['備註'] || '今天沒有複核。', { size: 'sm', color: LINE_C_.ink })], []));
  }
  var count = function (k) { return rows.filter(function (r) { return r['嚴重度'] === k; }).length; };
  var fixed = rows.filter(function (r) { return r['處理'] === '已修正'; });
  var pending = lineAdminPendingRows_(rows);
  var stateLabel = { '已完成': '已完成', '修正中': '修正套用中', '修正失敗': '修正套用失敗', '複核中': '複核進行中' }[state] || state;
  var tile = function (k) {
    return fxBox_('vertical', [fxText_(String(count(k)), { size: 'xl', weight: 'bold', color: LINE_ADMIN_SEV_COLOR_[k], align: 'center' }),
      fxText_(k, { size: 'xxs', color: LINE_ADMIN_SEV_COLOR_[k], weight: 'bold', align: 'center' })], { flex: 1 });
  };
  var shown = rows.filter(function (r) { return !only || r['嚴重度'] === only; }).slice()
    .sort(function (a, b) { return lineAdminSevRank_(a) - lineAdminSevRank_(b); });
  var sevPb = function (k) { return 'a=adminsev&d=' + encodeURIComponent(data.day) + '&s=' + encodeURIComponent(k); };
  var btns = only ? [fxBtn_(linePb_('看全部分級', sevPb(''), '看全部分級'), 'secondary')]
    : LINE_ADMIN_SEV_ORDER_.filter(function (k) { return count(k); }).map(function (k) {
      return fxBtn_(linePb_('看' + k + ' ' + count(k), sevPb(k), '看' + k), 'secondary');
    });
  if (data.url) { btns.push(fxBtn_(lineUri_('完整紀錄', data.url), 'secondary')); }
  var headColor = only ? (LINE_ADMIN_SEV_COLOR_[only] || '#0A4A3C') : '#0A4A3C';
  var head = lineAdminBubble_(fxHeader_('管理者・每日稽核', md + (only ? ' ' + only + ' ' + shown.length + ' 項' : ' 稽核結果'), headColor), [
    fxText_('比對 ' + (s['比對檔數'] || 0) + ' 檔・已修正 ' + fixed.length + ' 項・' + stateLabel, { size: 'sm', color: LINE_C_.ink }),
    fxBox_('horizontal', [tile('明確錯誤'), tile('待確認')], { margin: 'md' }),
    fxBox_('horizontal', [tile('邊界'), tile('複核錯')], { margin: 'sm' }),
    fxText_(!rows.length ? '網站內容與獨立判讀一致，今天沒有修改。' : !shown.length ? '這一級今天沒有項目。' :
      '往右滑看每一項；卡片顏色＝分級，標題寫處理狀態（已修正／只記錄／待你裁示）。', { size: 'sm', color: LINE_C_.ink, margin: 'md' }),
    pending.length && !only ? fxText_('待你裁示 ' + pending.length + ' 項，請看下一則。', { size: 'sm', weight: 'bold', color: LINE_C_.amber, margin: 'sm' }) : null,
    !only && lineAdminScreenNote_(data.screen) ? fxText_(lineAdminScreenNote_(data.screen), { size: 'sm', color: LINE_C_.ink, margin: 'sm' }) : null
  ], btns);
  var items = shown.map(function (r) { return lineAdminSevBubble_(r, data.day); });
  // 2026/11/12（管理者）：直播畫面辨識（逐字稿沒講名字、看畫面才知道是哪一檔）也一張一張列出來
  if (!only) { items = items.concat(lineAdminScreenRows_(data.screen).map(function (r) { return lineAdminScreenBubble_(r, data.day); })); }
  var bubbles = [head].concat(items.slice(0, LINE_ADMIN_ITEM_BUBBLES_));
  if (items.length > LINE_ADMIN_ITEM_BUBBLES_) { bubbles.push(lineAdminMoreBubble_(items.length - LINE_ADMIN_ITEM_BUBBLES_, data.url)); }
  var alt = md + (only ? ' ' + only + ' ' + shown.length + ' 項' : ' 稽核：已修正 ' + fixed.length + ' 項' + (pending.length ? '，待你裁示 ' + pending.length + ' 項' : ''));
  return { type: 'flex', altText: lineClip_(alt, 400), contents: bubbles.length > 1 ? { type: 'carousel', contents: bubbles } : head };
}
/** ② 待你裁示。沒有待裁示回 null。 */
function lineAdminPendingFlex_(data) {
  var pending = lineAdminPendingRows_(data.rows), md = lineMd_(data.day) || data.day;
  if (!pending.length) { return null; }
  var guide = lineAdminBubble_(fxHeader_('管理者・待你裁示', md + ' 共 ' + pending.length + ' 項', '#8A5A00'), lineAdminFormatLines_(), []);
  var items = pending.map(function (r) {
    var data2 = 'a=rulepick&d=' + encodeURIComponent(data.day) + '&c=' + encodeURIComponent(r['代號'] || '') + '&n=' + encodeURIComponent(r['名稱'] || '');
    return lineAdminItemBubble_('待裁示', r, [
      lineAdminLine_('網站現在', lineAdminCut_([r['網站分類'], r['修正前']].filter(String).join('｜'), LINE_ADMIN_FULL_)),
      lineAdminLine_('複核判斷', lineAdminCut_([r['複核分類'], r['判斷理由']].filter(String).join('｜'), LINE_ADMIN_FULL_)),
      lineAdminLine_('原句', r['原文依據'] ? '「' + lineAdminCut_(r['原文依據'], LINE_ADMIN_FULL_) + '」' : '')
    ], '#8A5A00', [fxBtn_(linePb_('裁示這一檔', data2, '裁示 ' + lineAdminName_(r)))]);
  });
  var bubbles = [guide].concat(items.slice(0, LINE_ADMIN_ITEM_BUBBLES_));
  if (items.length > LINE_ADMIN_ITEM_BUBBLES_) { bubbles.push(lineAdminMoreBubble_(items.length - LINE_ADMIN_ITEM_BUBBLES_, data.url)); }
  return { type: 'flex', altText: lineClip_(md + ' 待你裁示 ' + pending.length + ' 項：輸入「分類—說明」。', 400),
           contents: { type: 'carousel', contents: bubbles } };
}
/** 「買入／會員持股」→ 每個分類一個色塊。 */
function lineAdminCatChips_(cat) {
  return fxBox_('horizontal', String(cat || '').split('／').filter(String).map(function (c) {
    return lineAdminChip_(c, LINE_ADMIN_CAT_COLOR_[c] || LINE_C_.accent);
  }), { spacing: 'sm' });
}
function lineAdminConfirmFlex_(d) {
  return lineFlex_('確認裁示（管理者）：' + d.date + ' ' + d.name + ' ' + d.code + ' → ' + d.cat, lineAdminBubble_(
    fxHeader_('確認裁示・管理者身分', (lineMd_(d.date) || d.date) + ' ' + d.name + ' ' + d.code, '#0A4A3C'),
    [lineAdminCatChips_(d.cat),
     lineAdminLine_('管理者說明', d.text),
     d.basis ? lineAdminLine_('判定依據', d.basis) : null,
     fxNote_('送出後雲端會依原稿' + (d.basis ? '與當天會員通知' : '') + '寫修正、更新網站；雲端接手、完成時都會在這裡回報（約 5–20 分鐘），也可以隨時輸入「裁示進度」。只改這一檔，不改通用規則。')].filter(Boolean),
    [fxBtn_(linePb_('確認送出', 'a=ruleok&k=' + encodeURIComponent(d.id), '確認送出裁示')),
     fxBtn_(linePb_('取消', 'a=ruleno&k=' + encodeURIComponent(d.id), '取消這則裁示'), 'secondary')]));
}
/* v220：裁示每一個階段的標題與說明（回報、「裁示進度」共用）。 */
var LINE_ADMIN_STAGE_ = {
  '待處理': ['裁示已送出', '已記錄，等雲端接手。', '#5C8F7C'],
  '處理中': ['雲端已接手', '雲端正在讀原稿與當天通知、寫修正。', '#2F7A63'],
  '套用中': ['網站套用中', '修正已推到 GitHub，正在套用、讀回並刷新網站。', '#2F7A63'],
  '已完成': ['裁示已完成', '已套用並刷新網站。', '#0A4A3C'],
  '已記錄': ['裁示已記錄', '只記錄，網站沒有改。', '#2F7A63'],
  '失敗': ['裁示未完成', '網站沒有改。', '#8A5A00'],
  '已取消': ['裁示已取消', '網站沒有改。', '#8A958F']
};
function lineAdminRuleBubble_(r) {
  var st = String(r['狀態'] || '').trim(), stage = LINE_ADMIN_STAGE_[st] || [st || '裁示', '', '#8A958F'], ok = st === '已完成';
  var title = (lineMd_(r['日期']) || r['日期']) + ' ' + (r['名稱'] || '') + ' ' + (r['代號'] || '');
  return lineAdminBubble_(fxHeader_(stage[0], title, stage[2]), [
    lineAdminCatChips_(r['裁示分類']),
    lineAdminLine_('管理者說明', lineAdminCut_(r['管理者說明'], LINE_ADMIN_FULL_)),
    lineAdminLine_(ok ? '網站' : r['名稱'] === '管理者提問' && r['結果'] ? '回答' : '進度', lineAdminCut_(r['結果'] || stage[1], LINE_ADMIN_FULL_)),
    r['更新時間'] ? fxText_('更新：' + r['更新時間'], { size: 'xxs', color: LINE_C_.muted }) : null,
    ok ? fxNote_('網站已更新；12:30 狀態信與複核紀錄也會列在「今日網站修改」。更新網站不會重寄已寄出的信。') : null
  ].filter(Boolean), []);
}
/** 裁示回報：rows 是「管理者裁示」的列。 */
function lineAdminResultFlex_(rows) {
  var bubbles = rows.slice(0, 11).map(lineAdminRuleBubble_);
  var done = rows.filter(function (r) { return r['狀態'] === '已完成'; }).length;
  var alt = '裁示回報：完成 ' + done + ' 項' + (rows.length - done ? '，未完成或只記錄 ' + (rows.length - done) + ' 項' : '');
  return { type: 'flex', altText: alt, contents: bubbles.length > 1 ? { type: 'carousel', contents: bubbles } : bubbles[0] };
}
/** 雲端接手／套用中的進度回報。 */
function lineAdminStartedFlex_(rows) {
  var bubbles = rows.slice(0, 11).map(lineAdminRuleBubble_);
  var alt = '裁示進度：' + rows.map(function (r) { return (r['名稱'] || r['代號']) + ' ' + ((LINE_ADMIN_STAGE_[r['狀態']] || [r['狀態']])[0]); }).join('、');
  return { type: 'flex', altText: lineClip_(alt, 400), contents: bubbles.length > 1 ? { type: 'carousel', contents: bubbles } : bubbles[0] };
}
/** 純函式：「LINE回報」欄的值 → 回報到哪一段。舊版只寫時間戳記＝已回報結果。 */
function lineAdminReported_(v) {
  v = String(v || '').trim();
  return !v ? '' : /^接手 /.test(v) ? 'started' : 'final';
}
/** 純函式：這一輪要送哪些回報。rows 是「管理者裁示」的列。 */
function lineAdminReportPlan_(rows) {
  var started = [], final = [];
  rows.forEach(function (r) {
    var st = String(r['狀態'] || '').trim(), rep = lineAdminReported_(r['LINE回報']);
    if (/^(?:已完成|失敗|已記錄|待確認)$/.test(st) && rep !== 'final') { final.push(r); }
    else if (/^(?:處理中|套用中)$/.test(st) && !rep && r['裁示分類'] !== '對話') { started.push(r); }   // 對話已即時回「已交給雲端」，不再推接手
  });
  return { started: started, final: final };
}

/* ---------------- 互動：查看、挑選、裁示、確認 ---------------- */
/** 2026/11/11（管理者）：使用者端不透露管理者功能；只有綁定過管理者的帳號（目前是使用者身分）才提示怎麼切換。 */
function lineAdminDeny_(uid, ch) {
  var who = null;
  try { who = uid ? lineFindSub_(uid, ch) : null; } catch (e) { who = null; }
  if (who && who.tester) { return [lineText_('這是管理者功能，你現在是使用者身分。要用的話先輸入「管理者登入」。', lineQuickMain_())]; }
  return [lineText_('目前沒有提供這項功能。可以查今日整理、個股紀錄、持股追蹤，或管理 LINE 通知。', lineQuickMain_())];
}
/** 純函式：差異明細裡屬於這一檔的列（代號或名稱相符）。 */
function lineAdminRowsForStock_(rows, stock) {
  var q = String(stock || '').replace(/\s+/g, '');
  if (!q) { return []; }
  return (rows || []).filter(function (r) {
    var code = String(r['代號'] || '').trim(), name = String(r['名稱'] || '').replace(/\s+/g, '');
    return (code && code !== '—' && (q === code || q.indexOf(code) >= 0)) || (name.length >= 2 && (q === name || q.indexOf(name) >= 0));
  });
}
/** 2026/11/11（管理者）：問某一檔（「鴻海為什麼是邊界」）只回那一檔的卡，不把整天的稽核都丟出來。 */
function lineAdminStockReviewFlex_(data, hits) {
  var md = lineMd_(data.day) || data.day;
  var bubbles = hits.slice(0, LINE_ADMIN_ITEM_BUBBLES_).map(function (r) { return lineAdminSevBubble_(r, data.day); });
  var alt = md + ' ' + lineAdminName_(hits[0]) + '：' + hits.map(function (r) { return (r['嚴重度'] || '') + '・' + lineAdminRowState_(r); }).join('、');
  var msg = { type: 'flex', altText: lineClip_(alt, 400), contents: bubbles.length > 1 ? { type: 'carousel', contents: bubbles } : bubbles[0] };
  msg.quickReply = { items: lineAdminQuick_().map(function (a) { return { type: 'action', action: a }; }) };
  return msg;
}
function lineAdminReviewReply_(day, only, stock) {
  var data = day ? lineAdminReviewData_(day, false) : lineAdminReviewData_(todayStr_(), true);
  if (!data) { return [lineText_(day ? (lineMd_(day) || day) + ' 沒有複核紀錄（休市、沒有影片，或那天複核沒有執行）。' : '還沒有複核紀錄。', lineAdminQuick_())]; }
  if (stock) {
    var hits = lineAdminRowsForStock_(data.rows, stock);
    if (hits.length) { return [lineAdminStockReviewFlex_(data, hits)]; }
    return [lineText_((lineMd_(data.day) || data.day) + ' 的複核沒有提到「' + lineClip_(stock, 12) + '」：網站和獨立判讀一致，沒有差異。', lineAdminQuick_())];
  }
  only = LINE_ADMIN_SEV_ORDER_.indexOf(only) >= 0 ? only : '';
  if (only) { return [lineAdminReviewFlex_(data, only)]; }
  var out = [lineAdminReviewFlex_(data)], p = lineAdminPendingFlex_(data);
  if (p) { out.push(p); }
  return out;
}
function lineAdminPendingReply_(day) {
  var data = day ? lineAdminReviewData_(day, false) : lineAdminReviewData_(todayStr_(), true);
  if (day && !data) { return [lineText_((lineMd_(day) || day) + ' 沒有複核紀錄（休市、沒有影片，或那天複核沒有執行）。', lineAdminQuick_())]; }
  var p = data && lineAdminPendingFlex_(data);
  var qs = lineAdminQuestionsFlex_(lineAdminQuestions_('待回答'));   // 2026/11/11：每日複核要你決定的題目
  if (p || qs) { return [qs, p].filter(Boolean); }
  return [lineText_((data ? (lineMd_(data.day) || data.day) + ' ' : '') + '沒有待你裁示的項目。要改其他股票，直接輸入「代號 分類—說明」。', lineAdminQuick_())];
}
function lineAdminPickReply_(uid, act) {
  var ctx = { date: String(act.d || todayStr_()), code: String(act.c || ''), name: String(act.n || '') };
  CacheService.getScriptCache().put('line_rule_ctx_' + uid, JSON.stringify(ctx), 1800);
  return [lineText_('請輸入對「' + (lineMd_(ctx.date) || ctx.date) + ' ' + ctx.name + ' ' + ctx.code + '」的裁示：\n分類—說明\n例如：觀望注意—原稿說等拉回再看，不是不碰\n可用分類：' +
    LINE_ADMIN_CATS_.join('、'), lineAdminQuick_())];
}
function lineAdminRuleReply_(uid, rule) {
  var cache = CacheService.getScriptCache(), ctx = null;
  try { ctx = JSON.parse(cache.get('line_rule_ctx_' + uid) || 'null'); } catch (e) { ctx = null; }
  var today = todayStr_();
  var when = rule.month ? lineAdminRuleDate_(rule, today) : { date: ctx && !rule.code && !rule.name ? ctx.date : today };
  if (when.error) { return [lineText_(when.error, lineAdminQuick_())]; }
  var code = rule.code, name = '';
  if (!code && rule.name) {
    var hit = lineResolveStock_(rule.name);
    if (hit.code) { code = hit.code; name = hit.name; }
    else { return [lineText_('找不到「' + rule.name + '」這檔股票。請改用代號，例如「2330 ' + rule.cat + '—' + lineAdminCut_(rule.text, 20) + '」。', lineAdminQuick_())]; }
  }
  if (!code && ctx && ctx.date === when.date) { code = ctx.code; name = ctx.name; }
  if (!code) {
    var data = lineAdminReviewData_(when.date, false), pend = data ? lineAdminPendingRows_(data.rows) : [];
    if (pend.length === 1) { code = pend[0]['代號']; name = pend[0]['名稱']; }
  }
  if (!code) {
    return [lineText_('要裁示哪一檔？請先按卡片上的「裁示這一檔」，或在前面加代號，例如「2330 ' + rule.cat + '—' + lineAdminCut_(rule.text, 20) + '」。', lineAdminQuick_())];
  }
  if (!name) { var r2 = lineResolveStock_(code); name = r2.name || ''; }
  var draft = { id: 'R' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100),
                date: when.date, code: code, name: name, cat: rule.cat, text: lineClip_(rule.text, 500) };
  cache.put('line_rule_draft_' + uid, JSON.stringify(draft), 900);
  return [lineAdminConfirmFlex_(draft)];
}
function lineAdminRuleOk_(uid, key) {
  var cache = CacheService.getScriptCache(), d = null;
  try { d = JSON.parse(cache.get('line_rule_draft_' + uid) || 'null'); } catch (e) { d = null; }
  if (!d || d.id !== key) { return [lineText_('這則裁示已逾時或已送出過，請重新輸入。', lineAdminQuick_())]; }
  cache.remove('line_rule_draft_' + uid);
  cache.remove('line_rule_ctx_' + uid);
  var book = lineAdminBook_();
  if (!book) { return [lineText_('複核紀錄試算表還沒建立，裁示沒有送出。', lineAdminQuick_())]; }
  var sh = lineAdminRuleSheet_(book), now = lineNow_();
  var row = { '建立時間': now, '裁示ID': d.id, '日期': d.date, '代號': d.code, '名稱': d.name, '裁示分類': d.cat, '管理者說明': d.text,
              '來源': 'LINE', '管理者': lineMask_(uid), '狀態': '待處理', '分支': '', '結果': '', '更新時間': now, 'LINE回報': '' };
  withLock_(function () {
    sh.getRange(Math.max(sh.getLastRow(), 1) + 1, 1, 1, LINE_ADMIN_RULE_COLS_.length).setValues([LINE_ADMIN_RULE_COLS_.map(function (k) { return row[k]; })]);
  });
  if (d.qid) { try { lineAdminQuestionMark_(d.qid, d.said || d.text, d.id); } catch (eq) { Logger.log('管理者問題標記失敗：' + eq); } }
  lineSetProp_('LINE_RULE_OPEN', '1');
  var fired = lineAdminFire_([d.id]);
  var tail = fired.ok ? '雲端已開始處理，完成後在這裡回報（約 5–20 分鐘）。' :
    '已記錄，但雲端觸發' + (fired.reason === 'unset' ? '尚未設定' : '暫時失敗（' + fired.reason + '）') + '；五分鐘排程會再試。';
  return [lineText_('已送出裁示：' + (lineMd_(d.date) || d.date) + ' ' + d.name + ' ' + d.code + ' → ' + d.cat + '\n' + tail, lineAdminQuick_())];
}
function lineAdminRuleNo_(uid) {
  CacheService.getScriptCache().remove('line_rule_draft_' + uid);
  return [lineText_('已取消這則裁示，網站不會改。', lineAdminQuick_())];
}

/* ---------------- v220：一般句子的裁示、身分確認、裁示進度 ---------------- */
/** 純函式：差異明細裡還沒處理完的列（明確錯誤或待確認、不是已修正／只記錄），最近 days 天，新的在前。 */
function lineAdminOpenRows_(rows, today, days) {
  var t = Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) - 1, Number(today.slice(8, 10)));
  return (rows || []).filter(function (r) {
    var d = String(r['日期'] || '').replace(/-/g, '/');
    if (!/^\d{4}\/\d{2}\/\d{2}$/.test(d)) { return false; }
    var age = (t - Date.UTC(Number(d.slice(0, 4)), Number(d.slice(5, 7)) - 1, Number(d.slice(8, 10)))) / 86400000;
    return age >= 0 && age <= days && /^(?:明確錯誤|待確認)$/.test(r['嚴重度'] || '') && !/^(?:已修正|只記錄)$/.test(r['處理'] || '') &&
      String(r['代號'] || '').trim() && String(r['代號']).trim() !== '—';
  }).sort(function (a, b) { return String(b['日期']).localeCompare(String(a['日期'])); });
}
/** 純函式：一般句子的裁示要套到哪一檔、哪一天。open 是 lineAdminOpenRows_ 的結果；resolve(q) 回 { code, name }。 */
function lineAdminPickTarget_(free, open, ctx, resolve, today) {
  var flat = String(free.text || '').replace(/\s+/g, '');
  var code = '', name = '';
  if (free.code) { var r1 = resolve(free.code) || {}; code = r1.code || free.code; name = r1.name || ''; }
  if (!code) {
    var hit = (open || []).filter(function (r) { return (r['名稱'] && flat.indexOf(r['名稱']) >= 0); })[0];
    if (hit) { code = String(hit['代號']).trim(); name = hit['名稱']; }
  }
  if (!code && free.lead) { var r2 = resolve(free.lead) || {}; if (r2.code) { code = r2.code; name = r2.name || ''; } }
  if (!code && ctx && ctx.code) { code = ctx.code; name = ctx.name; }
  if (!code) { return { error: 'stock' }; }
  var when;
  if (free.month) { when = lineAdminRuleDate_(free, today); if (when.error) { return { error: when.error }; } }
  else {
    var row = (open || []).filter(function (r) { return String(r['代號']).trim() === code; })[0];
    when = { date: row ? String(row['日期']).replace(/-/g, '/') : ctx && ctx.code === code && ctx.date ? ctx.date : today };
  }
  return { date: when.date, code: code, name: name };
}
function lineAdminFreeReply_(uid, free) {
  var cache = CacheService.getScriptCache(), ctx = null, today = todayStr_();
  try { ctx = JSON.parse(cache.get('line_rule_ctx_' + uid) || 'null'); } catch (e) { ctx = null; }
  var book = lineAdminBook_(), open = book ? lineAdminOpenRows_(lineAdminReadTab_(book, '差異明細', ''), today, LINE_ADMIN_DAYS_BACK_) : [];
  var t = lineAdminPickTarget_(free, open, ctx, function (q) { var h = lineResolveStock_(q); return h && h.code ? h : null; }, today);
  if (t.error === 'stock') {
    // 2026/11/11：認不出是哪一檔時，先請第一關（Claude Sonnet）看整句；它也判斷不了才請管理者補代號
    var ai = typeof lineAdminAi_ === 'function' ? lineAdminAi_(uid, free.src || free.raw || free.text) : null;
    if (ai) { return ai; }
    return [lineText_('這句看起來是裁示，但認不出是哪一檔。請在前面加代號或股名，例如「8210 ' + free.cats.join('或') + '—' + lineAdminCut_(free.text, 20) + '」，或先按卡片上的「裁示這一檔」。', lineAdminQuick_())];
  }
  if (t.error) { return [lineText_(t.error, lineAdminQuick_())]; }
  if (!t.name) { var r2 = lineResolveStock_(t.code); t.name = r2.name || ''; }
  var draft = { id: 'R' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100),
                date: t.date, code: t.code, name: t.name, cat: free.cats.join('／'), text: lineClip_(free.text, 500),
                basis: free.notice ? '依當天會員通知（簡訊）的方向判定：簡訊優先；買入與會員持股同時成立就兩列都留' : '' };
  cache.put('line_rule_draft_' + uid, JSON.stringify(draft), 900);
  return [lineAdminConfirmFlex_(draft)];
}
/* ---------------- 管理者指示（2026/11/11 管理者） ----------------
   以前 LINE 只會把「股票 分類—說明」這種逐檔裁示交給雲端；管理者回答每日複核提出的問題、補充判讀規則
   （例如「追買不算外洩，外洩只看價格；行程是 8210 勤誠」）這類一般句子，會被當成查股或服務範圍外，雲端收不到。
   現在：開著管理者模式、不是指令／逐檔裁示／查詢、讀起來像指示的句子，先出確認卡；按「確認送出」後寫進
   「管理者裁示」（裁示分類＝指示），觸發雲端。雲端讀那天的原稿與複核紀錄核對後，能改的改網站、該記的記給週五檢討，
   接手與結果照逐檔裁示一樣回報到 LINE。 */
/** 純函式：一般句子是不是管理者的指示（不是查詢、不是問句）。 */
function lineAdminLooksLikeInstruction_(raw) {
  var flat = String(raw || '').replace(/\s+/g, '');
  if (flat.length < 15 || flat.length > 600) { return false; }
  if (/^(?:請|幫我|麻煩)?(?:查|查詢|看一下|找)/.test(flat) && flat.length < 25) { return false; }
  if (/(?:嗎|呢|\?|？)[。！!]*$/.test(flat) && !/(?:請|幫我|應該|不算|就是|其實|改成|寫進|加入)/.test(flat)) { return false; }
  return /(?:請|幫我|應該|應當|不算|算是|就是|其實|改成|改為|寫進|加入|以後|之後|裁示|判定|確認|不要|不用|要把|記得|規則|工作流|流程|外洩|同音|指的是|講的是)/.test(flat);
}
/** 純函式：管理者模式下這句話值不值得送雲端（太短、純符號、打招呼不送）。 */
function lineAdminSendable_(raw) {
  var flat = String(raw || '').replace(/[\s，,。.！!？?～~、…]+/g, '');
  if (flat.length < 4 || flat.length > 600) { return false; }
  return !/^(?:你好|您好|哈囉|嗨|早安|午安|晚安|謝謝|感謝|謝啦|好的|好喔|收到|了解|知道了|ok|OK|沒事)+$/.test(flat);
}
/** 純函式：管理者的句子是問題（要雲端查了回答）還是指示（要雲端照做）。 */
function lineAdminIsQuestion_(raw) {
  var flat = String(raw || '').replace(/\s+/g, '');
  return /(?:嗎|呢|了沒|好沒|沒有?|\?|？)[。！!]*$/.test(flat) || /有沒有|是不是|是否|哪些|哪幾|什麼|怎麼|如何|為什麼|為何|多少|幾檔|列出/.test(flat);
}
/** 查得到的股票（代號、正式名稱、已確認別名）。讀不到代號表時當作查不到。 */
function lineAdminStockHit_(q) {
  try { var r = lineResolveStock_(q); return !!(r && !r.none && (r.code || (r.choices && r.choices.length))); } catch (e) { return false; }
}
function lineAdminInstructionFlex_(d) {
  var ask = d.name === '管理者提問', label = ask ? '管理者提問' : '管理者指示';
  return lineFlex_('送給雲端・' + label + '：' + lineAdminCut_(d.said || d.text, 60), lineAdminBubble_(
    fxHeader_('送給雲端・' + label, '對應 ' + (lineMd_(d.date) || d.date) + ' 的複核', '#0A4A3C'),
    [lineAdminLine_(ask ? '提問內容' : '指示內容', lineAdminCut_(d.said || d.text, LINE_ADMIN_FULL_)),
     d.summary ? lineAdminLine_('我的理解', lineAdminCut_(d.summary, LINE_ADMIN_FULL_)) : null,
     fxNote_(ask ? '送出後雲端會讀那天的原稿與複核紀錄查證後回答，不改網站；答案在這裡回報（約 3–10 分鐘），也可以隨時輸入「裁示進度」。'
       : '送出後雲端會讀那天的原稿與複核紀錄核對：能改的直接改網站並讀回，屬於流程規則的寫進週五檢討清單。雲端接手、完成都會在這裡回報（約 5–20 分鐘），也可以隨時輸入「裁示進度」。')],
    [fxBtn_(linePb_('確認送出', 'a=ruleok&k=' + encodeURIComponent(d.id), '確認送出' + (ask ? '提問' : '指示'))),
     fxBtn_(linePb_('當作一般查詢', 'a=rulequery', '當作一般查詢'), 'secondary'),
     fxBtn_(linePb_('取消', 'a=ruleno&k=' + encodeURIComponent(d.id), '取消這則指示'), 'link')]));
}
/** summary＝第一關（Claude Sonnet）對這句話的理解；ask＝true 提問／false 指示／undefined 用規則判斷。 */
function lineAdminInstructionReply_(uid, raw, summary, ask, day) {
  var data = null;
  if (!day) { try { data = lineAdminReviewData_(todayStr_(), true); } catch (e) { data = null; } }
  var said = lineClip_(String(raw || '').trim(), 500);
  var isAsk = typeof ask === 'boolean' ? ask : lineAdminIsQuestion_(raw);
  summary = lineClip_(String(summary || '').trim(), 300);
  var draft = { id: 'R' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100),
                date: day || (data ? data.day : todayStr_()), code: '', name: isAsk ? '管理者提問' : '管理者指示', cat: '指示', said: said, summary: summary,
                // 雲端看的是管理者原話；第一關的理解附在後面，標明出處，原話為準
                text: summary ? lineClip_(said + '\n〔第一關理解，原話為準〕' + summary, 800) : said };
  var cache = CacheService.getScriptCache();
  cache.put('line_rule_draft_' + uid, JSON.stringify(draft), 900);
  cache.put('line_rule_text_' + uid, String(raw || ''), 900);   // 「當作一般查詢」用
  return [lineAdminInstructionFlex_(draft)];
}

/** 已綁定、但目前是使用者身分時送出像裁示的句子：先問要不要切換成管理者。 */
function lineAdminIdentityFlex_() {
  return lineFlex_('你目前是使用者身分。這句看起來是管理者裁示，要切換成管理者並送出嗎？', lineAdminBubble_(
    fxHeader_('身分確認', '你目前是使用者身分', '#8A5A00'),
    [fxText_('這句看起來是管理者裁示。你的帳號已綁定管理者，但現在登出（使用者模式），所以還沒有送出。', { size: 'sm', color: LINE_C_.ink }),
     fxNote_('選「切換管理者並裁示」會開啟管理者模式，接著出現確認卡；按確認送出才會改網站。')],
    [fxBtn_(linePb_('切換管理者並裁示', 'a=ruleresume', '切換管理者並裁示')),
     fxBtn_(linePb_('當作一般查詢', 'a=rulequery', '當作一般查詢'), 'secondary')]));
}
function lineAdminIdentityReply_(uid, raw) {
  CacheService.getScriptCache().put('line_rule_text_' + uid, String(raw || ''), 900);
  return [lineAdminIdentityFlex_()];
}
/** 「切換管理者並裁示」：開管理者模式，再把剛才那句當裁示處理。 */
function lineAdminResumeReply_(uid, ch) {
  var s = lineFindSub_(uid, ch);
  if (!s.tester) { return lineAdminOnReply_(uid, ch); }
  var cache = CacheService.getScriptCache(), raw = cache.get('line_rule_text_' + uid);
  lineAdminSetMode_(uid, ch, true);
  LINE_ADMIN_CTX_ = true;
  if (!raw) { return [lineText_('已切換為管理者身分。剛才那句已逾時，請再輸入一次。', lineAdminQuick_())]; }
  cache.remove('line_rule_text_' + uid);
  var rule = lineAdminParseRuling_(raw), free = rule ? null : lineAdminLooseRuling_(raw);
  var out = rule ? lineAdminRuleReply_(uid, rule) : free ? lineAdminFreeReply_(uid, free) : [lineText_('這句不像裁示，請改用「分類—說明」。', lineAdminQuick_())];
  return [lineText_('已切換為管理者身分。')].concat(out);
}
function lineAdminQueryText_(uid) {
  var cache = CacheService.getScriptCache(), raw = cache.get('line_rule_text_' + uid) || '';
  cache.remove('line_rule_text_' + uid);
  return raw;
}
/** 「裁示進度」：最近五則裁示的狀態。 */
function lineAdminProgressReply_() {
  var book = lineAdminBook_();
  var rows = book ? lineAdminReadTab_(book, LINE_ADMIN_RULE_TAB_, '').filter(function (r) { return r['裁示ID']; }) : [];
  if (!rows.length) { return [lineText_('還沒有裁示紀錄。', lineAdminQuick_())]; }
  var last = rows.slice(-5).reverse(), msg = lineAdminStartedFlex_(last);
  msg.altText = lineClip_('裁示進度（最近 ' + last.length + ' 則）：' + msg.altText.replace(/^裁示進度：/, ''), 400);
  msg.quickReply = { items: lineAdminQuick_().map(function (a) { return { type: 'action', action: a }; }) };
  return [msg];
}

/** 「測試雲端」：只檢查觸發設定與雲端排程能不能啟動；沒有待處理裁示時排程讀完佇列就結束，不改網站。 */
function lineAdminTestReply_() {
  var r = lineAdminFire_(['測試（沒有待處理裁示，讀完佇列就結束）']);
  if (r.ok) { return [lineText_('雲端觸發成功：「盤勢有據 管理者裁示」已啟動。沒有待處理裁示時它讀完佇列就結束，不會改網站（約 1–3 分鐘）。', lineAdminQuick_())]; }
  return [lineText_(r.reason === 'unset' ? '雲端觸發尚未設定：Apps Script 指令碼屬性要有 CLAUDE_RULING_FIRE_URL（…/routines/trig_…/fire）與 CLAUDE_RULING_FIRE_TOKEN。'
    : '雲端觸發失敗（' + r.reason + '）。HTTP 401 表示 Token 不對或已重新產生；404 表示 Fire URL 不對。', lineAdminQuick_())];
}

/* ---------------- 觸發雲端排程 ---------------- */
function lineAdminFire_(ids) {
  var url = lineProp_('CLAUDE_RULING_FIRE_URL'), token = lineProp_('CLAUDE_RULING_FIRE_TOKEN');
  lineSetProp_('LINE_RULE_FIRE_AT', String(Date.now()));
  if (!url || !token || !/^https:\/\/api\.anthropic\.com\/v1\/claude_code\/routines\/trig_[\w-]+\/fire$/.test(url)) { return { ok: false, reason: 'unset' }; }
  try {
    var res = UrlFetchApp.fetch(url, { method: 'post', contentType: 'application/json', muteHttpExceptions: true,
      headers: { Authorization: 'Bearer ' + token, 'anthropic-beta': 'experimental-cc-routine-2026-04-01', 'anthropic-version': '2023-06-01' },
      payload: JSON.stringify({ text: 'LINE 管理者裁示待處理：' + (ids || []).join(',') }) });
    var code = res.getResponseCode();
    return code >= 200 && code < 300 ? { ok: true } : { ok: false, reason: 'HTTP ' + code };
  } catch (e) {
    return { ok: false, reason: '連線失敗' };
  }
}

/* ---------------- 第一關：模型理解管理者的話（2026/11/11 管理者；預設 Gemini，設了 ANTHROPIC_API_KEY 則用 Claude Sonnet） ---------------- */
// 管理者模式下不是固定指令、也不是單純查股的句子，先請 Claude Sonnet 5.5 理解想做什麼：
//   查詢 → 從複核紀錄直接回答，或出既有卡片（稽核分級、待裁示、裁示進度、格式、查股）；
//   要改分類、網站、複核判定或規則 → 出「送給雲端」確認卡，按「確認送出」才交給 Opus 雲端排程核對原稿並套用。
// 金鑰放指令碼屬性 ANTHROPIC_API_KEY；沒設、逾時或回覆不合格式就照舊用規則與 Gemini，不讓管理者卡住。
var LINE_ADMIN_AI_MODEL_ = 'claude-sonnet-5-5';
var LINE_ADMIN_AI_URL_ = 'https://api.anthropic.com/v1/messages';
var LINE_ADMIN_AI_INTENTS_ = ['answer', 'review', 'pending', 'progress', 'format', 'stock', 'change', 'ask_cloud', 'chat', 'unclear'];
var LINE_ADMIN_AI_SCHEMA_ = {
  type: 'object',
  properties: {
    intent: { type: 'string', enum: LINE_ADMIN_AI_INTENTS_ },
    date: { type: 'string', description: 'YYYY/MM/DD，沒提日期就空字串' },
    severity: { type: 'string', enum: ['', '明確錯誤', '待確認', '邊界', '複核錯'] },
    stock: { type: 'string' },
    reply: { type: 'string' },
    summary: { type: 'string' }
  },
  required: ['intent', 'date', 'severity', 'stock', 'reply', 'summary'],
  additionalProperties: false
};
var LINE_ADMIN_AI_SYSTEM_ = [
  '你是「盤勢有據」LINE 機器人的第一關，對話對象是已驗證的網站管理者。網站每天整理一支股市直播，雲端每天中午做寄信前複核，把差異分成四級：明確錯誤、待確認、邊界、複核錯（複核自己判錯）。',
  '你的工作：理解管理者這一句話想做什麼，只回 JSON。intent：',
  'review＝想看某天稽核／複核結果，或某一分級的明細（例如「待確認的明細是什麼」→ review，severity 填待確認）；只問某一檔時 stock 填那一檔，只回那一檔；',
  '問「某檔為什麼是邊界／待確認／被改」這類單一股票的原因，用 answer 依那一檔的判斷理由回答（reply 開頭寫日期、名稱代號、分級與處理狀態），不要用 review 列出整天；',
  'pending＝想看還要他裁示／決定的項目；progress＝想看他之前裁示的處理進度；format＝問裁示怎麼輸入；',
  'stock＝只是想查某檔股票在網站上的紀錄（stock 填名稱或代號）；',
  'answer＝用下面提供的複核資料或裁示紀錄就能回答的問題（reply 寫答案）；',
  'change＝要改東西：某檔分類或說明、網站文字、複核判定、判讀規則或流程，或回答複核提出的問題並下決定（summary 用一兩句寫清楚要改什麼、哪一天、哪一檔、依據是什麼）；',
  'ask_cloud＝要讀原稿、會員通知、網站內容等沒提供的資料才能回答的問題（summary 寫要查什麼）；',
  'chat＝打招呼、道謝（reply 簡短回應）；unclear＝看不懂或缺關鍵資訊（reply 用一句話問清楚，可給兩個選項）。',
  '規則：只根據提供的資料回答，不猜不補，資料沒有就用 ask_cloud。語音輸入常有同音錯字：「才是」多半是「裁示」，「複合錯」是「複核錯」，「每日季」是「每日稽核」。',
  'reply 用繁體中文，口語直接，350 字內；列項目時寫日期、名稱代號、分級與處理狀態。不寫會員通知或簡訊原文，不給投資建議。',
  '你不能修改任何東西，也不要說已經改了；要改一律回 change，等管理者確認後才交給雲端。date 把相對日期換成 YYYY/MM/DD，沒提就空字串；severity 只有指定分級時才填。'
].join('\n');
/** 給第一關的資料：最近一次複核的摘要與差異明細、最近的裁示。只放判斷需要的欄位。 */
function lineAdminAiContext_() {
  var out = { 複核日: '', 狀態: '', 差異明細: [], 最近裁示: [] };
  try {
    var data = lineAdminReviewData_(todayStr_(), true);
    if (data) {
      out.複核日 = data.day; out.狀態 = String((data.summary || {})['狀態'] || ''); out.比對檔數 = String((data.summary || {})['比對檔數'] || '');
      out.差異明細 = (data.rows || []).slice(0, 40).map(function (r) {
        return { 代號: r['代號'] || '', 名稱: r['名稱'] || '', 網站分類: lineAdminCut_(r['網站分類'], 60), 複核分類: lineAdminCut_(r['複核分類'], 60),
                 差異類型: r['差異類型'] || '', 嚴重度: r['嚴重度'] || '', 處理: lineAdminRowState_(r),
                 判斷理由: lineAdminCut_(r['判斷理由'], 120), 修正後: lineAdminCut_(r['修正後'], 80) };
      });
    }
    var book = lineAdminBook_();
    if (book) {
      out.最近裁示 = lineAdminReadTab_(book, LINE_ADMIN_RULE_TAB_, '').filter(function (r) { return r['裁示ID']; }).slice(-8).map(function (r) {
        return { 日期: r['日期'], 名稱: r['名稱'], 代號: r['代號'], 分類: r['裁示分類'], 狀態: r['狀態'], 說明: lineAdminCut_(r['管理者說明'], 60), 結果: lineAdminCut_(r['結果'], 140) };
      });
    }
    out.待回答問題 = lineAdminQuestions_('待回答').slice(0, 6).map(function (r) { return { 問題ID: r['問題ID'], 日期: r['日期'], 問題: lineAdminCut_(r['問題'], 120), 選項: lineAdminQOptions_(r) }; });
  } catch (e) { /* 讀不到就只靠句子判斷 */ }
  return out;
}
/** 純函式：檢查第一關的回覆；不合格回 null。 */
function lineAdminAiParse_(j) {
  if (!j || j.stop_reason === 'refusal' || j.stop_reason === 'max_tokens') { return null; }
  var text = (j.content || []).filter(function (b) { return b && b.type === 'text'; }).map(function (b) { return b.text; }).join('');
  var o;
  try { o = JSON.parse(text); } catch (e) { return null; }
  if (!o || LINE_ADMIN_AI_INTENTS_.indexOf(o.intent) < 0) { return null; }
  return { intent: o.intent, date: /^20\d{2}\/\d{2}\/\d{2}$/.test(String(o.date || '')) ? String(o.date) : '',
           severity: LINE_ADMIN_SEV_ORDER_.indexOf(o.severity) >= 0 ? o.severity : '',
           stock: String(o.stock || '').slice(0, 20), reply: lineClip_(String(o.reply || '').trim(), 600), summary: lineClip_(String(o.summary || '').trim(), 300) };
}
function lineAdminAiCall_(raw, context) {
  var key = lineProp_('ANTHROPIC_API_KEY');
  if (!key) { return null; }
  var body = {
    model: LINE_ADMIN_AI_MODEL_, max_tokens: 4000, system: LINE_ADMIN_AI_SYSTEM_,
    output_config: { effort: 'low', format: { type: 'json_schema', schema: LINE_ADMIN_AI_SCHEMA_ } },
    fallbacks: 'default',   // 安全分類器拒答時，伺服器改用備援模型重跑同一個請求
    messages: [{ role: 'user', content: '今天（台北）：' + todayStr_() + '\n複核資料（JSON）：' + JSON.stringify(context || {}) +
      '\n\n管理者這一句：' + String(raw || '').slice(0, 600) }]
  };
  try {
    var res = UrlFetchApp.fetch(LINE_ADMIN_AI_URL_, { method: 'post', contentType: 'application/json', muteHttpExceptions: true,
      headers: { 'x-api-key': key, 'anthropic-version': '2026-10-21', 'anthropic-beta': 'server-side-fallback-2026-07-01' },
      payload: JSON.stringify(body) });
    var code = res.getResponseCode();
    if (code < 200 || code >= 300) { Logger.log('LINE 第一關 HTTP ' + code + ' ' + String(res.getContentText()).slice(0, 300)); return null; }
    return lineAdminAiParse_(JSON.parse(res.getContentText()));
  } catch (e) {
    Logger.log('LINE 第一關失敗：' + e);
    return null;
  }
}
/** 第一關的理解 → 回覆。回 null 表示交回規則處理。 */
function lineAdminAiReply_(uid, raw, ai) {
  switch (ai.intent) {
    case 'review': return lineAdminReviewReply_(ai.date, ai.severity, ai.stock);
    case 'pending': return lineAdminPendingReply_(ai.date);
    case 'progress': return lineAdminProgressReply_();
    case 'format': return [lineAdminFormatFlex_()];
    case 'stock': return ai.stock && lineAdminStockHit_(ai.stock) ? lineStockReply_(ai.stock, uid) : null;
    case 'change': return lineAdminInstructionReply_(uid, raw, ai.summary, false, ai.date);
    case 'ask_cloud': return lineAdminInstructionReply_(uid, raw, ai.summary, true, ai.date);
    default: return ai.reply ? [lineText_(ai.reply, lineAdminQuick_())] : null;
  }
}
/** 2026/11/11（管理者）：不另付 API 費用時，第一關用既有的 Gemini（Flash Lite），提示與回覆格式相同。 */
function lineAdminAiGemini_(raw, context) {
  if (typeof callGemini_ !== 'function') { return null; }
  var keys = '只回一個 JSON 物件，鍵固定為 intent、date、severity、stock、reply、summary（都是字串）。intent 只能是 ' +
    LINE_ADMIN_AI_INTENTS_.join('、') + '；severity 只能是空字串或 明確錯誤、待確認、邊界、複核錯。';
  try {
    var text = callGemini_(LINE_ADMIN_AI_SYSTEM_ + '\n' + keys,
      '今天（台北）：' + todayStr_() + '\n複核資料（JSON）：' + JSON.stringify(context || {}) + '\n\n管理者這一句：' + String(raw || '').slice(0, 600),
      { json: true, maxOut: 1500, thinkingLevel: 'low', maxWaitMs: 20000, singleAttempt: true });
    return lineAdminAiParse_({ stop_reason: 'end_turn', content: [{ type: 'text', text: String(text || '') }] });
  } catch (e) {
    Logger.log('LINE 第一關（Gemini）失敗：' + e);
    return null;
  }
}
/** 管理者模式的自由句子先走這裡：有 Claude 金鑰用 Claude Sonnet，否則用 Gemini；都失敗回 null（交回規則）。 */
function lineAdminAi_(uid, raw) {
  // 2026/11/11（管理者）：Claude 在雲端執行（訂閱內），句子送雲端；觸發沒設定或寫不進紀錄才退回模型直接判斷
  var cloud = lineAdminCloudChat_(uid, raw);
  if (cloud) { return cloud; }
  var context = lineAdminAiContext_();
  var ai = lineProp_('ANTHROPIC_API_KEY') ? lineAdminAiCall_(raw, context) : null;
  if (!ai) { ai = lineAdminAiGemini_(raw, context); }
  return ai ? lineAdminAiReply_(uid, raw, ai) : null;
}

/* ---------------- 管理者的一般問句（2026/11/10 管理者） ---------------- */
// 「11月9號待裁示的有哪些」以前被當成服務範圍外。先用規則抓「日期＋要看什麼」；規則抓不到、又是管理者時，
// 才請 Gemini（Flash Lite）只判斷意圖與日期，回答一律由既有函式從複核紀錄產生，模型不寫答案內容。
var LINE_ADMIN_INTENTS_ = ['review', 'pending', 'progress', 'format'];
/** 純函式：從句子取日期（11月9號、11/9、2026/11/09、昨天、前天、今天）。回傳 YYYY/MM/DD 或 ''。 */
function lineAdminSpokenDate_(raw, today) {
  var s = String(raw || '').replace(/[０-９]/g, function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); }).replace(/\s+/g, '');
  var base = String(today || '').split('/').map(Number), y = base[0], m, d, hit;
  if (!y) { return ''; }
  var shift = function (n) { var dt = new Date(Date.UTC(base[0], base[1] - 1, base[2] - n)); return dt.getUTCFullYear() + '/' + ('0' + (dt.getUTCMonth() + 1)).slice(-2) + '/' + ('0' + dt.getUTCDate()).slice(-2); };
  if (/前天/.test(s)) { return shift(2); }
  if (/昨天|昨日/.test(s)) { return shift(1); }
  if ((hit = s.match(/(?:(20\d{2})[年/.-])?(\d{1,2})(?:月|[/.-])(\d{1,2})(?:日|號|号)?/))) {
    y = hit[1] ? Number(hit[1]) : y; m = Number(hit[2]); d = Number(hit[3]);
    if (m < 1 || m > 12 || d < 1 || d > 31) { return ''; }
    if (!hit[1] && m > base[1]) { y -= 1; }                         // 一月問「12/30」是去年
    return y + '/' + ('0' + m).slice(-2) + '/' + ('0' + d).slice(-2);
  }
  if (/今天|今日/.test(s)) { return String(today); }
  return '';
}
/** 純函式：規則判斷管理者想看什麼。回傳 { intent, day } 或 null（沒有明確的查詢詞就不猜）。 */
function lineAdminQueryIntent_(raw, today) {
  var s = String(raw || '').replace(/\s+/g, '');
  if (!s || s.length > 60) { return null; }
  // 2026/11/11：「其實…就是…」「…不算…，請寫進…」這類是指示，不是查詢（交給 lineAdminLooksLikeInstruction_）
  if (/(?:不算|就是|其實|改成|改為|寫進|加入|應該)/.test(s)) { return null; }
  // 2026/11/11：「鴻海為什麼是邊界」問的是單一原因，不是整天的稽核清單
  if (/(?:為什麼|為何|怎麼會|原因|理由)/.test(s)) { return null; }
  // 2026/11/11：「今天有沒有需要管理者裁示（語音常寫成『才是』）／要我決定的事情」也是待裁示
  var intent = /待裁示|要裁示|需要裁示|待我裁示|待你裁示|還沒裁示|待確認|待處理/.test(s) ||
      /(?:需要|要|待|等)(?:管理者|管理員|我|你)(?:來)?(?:裁示|才是|決定|處理|確認|回覆)|管理者(?:才是|裁示|決定)的(?:事|項|內容|有)|待辦|待決定|要我決定/.test(s) ? 'pending'
    : /裁示進度|裁示狀態|處理到哪|處理進度|修正進度|修改進度/.test(s) ? 'progress'
    : /稽核|複核|改了什麼|修了什麼|修正了什麼|改了哪些|修了哪些|明確錯誤|邊界|複核錯/.test(s) ? 'review'
    : /怎麼裁示|裁示格式|裁示怎麼打|格式是什麼/.test(s) ? 'format' : '';
  if (!intent) { return null; }
  return { intent: intent, day: intent === 'format' || intent === 'progress' ? '' : lineAdminSpokenDate_(s, today) };
}
/** 規則判斷不了時才問 Gemini；只回 JSON 意圖與日期，失敗就回 null（照舊回服務範圍外）。 */
function lineAdminGeminiIntent_(raw, today) {
  if (typeof callGemini_ !== 'function') { return null; }
  var sys = '你是 LINE 機器人的意圖判斷器，使用者是網站管理者。只回 JSON：{"intent": "review|pending|progress|format|stock|instruction|other", "date": "YYYY/MM/DD 或空字串", "stock": "股票名稱或代號或空字串"}。' +
    'review＝想看某天複核／稽核結果、改了什麼、明確錯誤；pending＝想看某天還要他裁示的項目；progress＝想看裁示處理進度；format＝問裁示怎麼輸入；' +
    'stock＝想查某檔股票的紀錄；instruction＝在下指示、回答複核提出的問題或補充判讀規則；other＝其他。今天是 ' + today + '（台北）。相對日期換算成確切日期；沒提日期就給空字串。不要解釋。';
  try {
    var out = JSON.parse(String(callGemini_(sys, String(raw || '').slice(0, 200), { json: true, maxOut: 200, temperature: 0, maxWaitMs: 12000, singleAttempt: true }) || '{}'));
    var intent = String(out.intent || '');
    if (LINE_ADMIN_INTENTS_.indexOf(intent) < 0 && intent !== 'stock' && intent !== 'instruction') { return null; }
    var day = /^20\d{2}\/\d{2}\/\d{2}$/.test(String(out.date || '')) ? String(out.date) : '';
    return { intent: intent, day: day, stock: String(out.stock || '').slice(0, 20), via: 'gemini' };
  } catch (e) {
    return null;
  }
}
function lineAdminIntentReply_(q) {
  switch (q.intent) {
    case 'review': return lineAdminReviewReply_(q.day || '');
    case 'pending': return lineAdminPendingReply_(q.day || '');
    case 'progress': return lineAdminProgressReply_();
    case 'format': return [lineAdminFormatFlex_()];
    default: return null;
  }
}

/* ---------------- 裁示驗收卡（2026/11/10 管理者） ---------------- */
// 新版部署後，五分鐘排程主動推一張驗收卡給已綁定且開著管理者模式的帳號（每個版本只推一次，08:00–23:30）。
// 管理者照卡片格式回覆一則裁示 → 確認卡 → 雲端接手回報 → 套用結果回報，整條流程一次驗完。
var LINE_ADMIN_VERIFY_BUILD_ = '2026-11-10-line-admin-v220r1';
function lineAdminVerifyFlex_() {
  var steps = [['1 輸入', '照下面的格式回覆一則裁示（股票 分類—說明）'], ['2 確認', '馬上回一張確認卡，按「確認送出」才生效'],
               ['3 雲端接手', '約五分鐘內推一則「雲端已接手」'], ['4 結果', '網站改好並讀回後推「已完成」；改不了會說明原因'],
               ['隨時查', '輸入「裁示進度」看最近五則']];
  return lineFlex_('裁示驗收：請回覆一則「股票 分類—說明」，雲端會依原稿改網站並回報進度。', lineAdminBubble_(
    fxHeader_('管理者・裁示驗收', '請回覆一則裁示', '#0A4A3C'),
    steps.map(function (r) { return fxBox_('vertical', [fxText_(r[0], { size: 'sm', weight: 'bold', color: LINE_C_.ink }), fxText_(r[1], { size: 'xs', color: LINE_C_.muted })]); })
      .concat(lineAdminFormatLines_().slice(0, 3)),
    [fxBtn_(linePb_('待裁示', 'a=adminpending', '待裁示'), 'secondary'), fxBtn_(linePb_('裁示格式', 'a=adminformat', '裁示格式'), 'link')]));
}
function lineAdminVerifyTick_() {
  var props = PropertiesService.getScriptProperties();
  if (props.getProperty('LINE_ADMIN_VERIFY_SENT') === LINE_ADMIN_VERIFY_BUILD_) { return 'sent'; }
  var hhmm = Number(Utilities.formatDate(new Date(), 'Asia/Taipei', 'HHmm'));
  if (hhmm < 800 || hhmm > 2330) { return 'window'; }
  if (!lineAdminPushUids_().length) { return 'no-admin'; }
  var q = lineQueue_({ id: 'admin-verify|' + LINE_ADMIN_VERIFY_BUILD_, kind: 'admin', date: todayStr_(), source: '管理者裁示驗收卡',
    expiresAt: Date.now() + 12 * 3600 * 1000, messages: [lineAdminVerifyFlex_()] });
  props.setProperty('LINE_ADMIN_VERIFY_SENT', LINE_ADMIN_VERIFY_BUILD_);
  if (q.created) { lineDeliverTick_({ only: q.id, budgetMs: 30000 }); }
  return q.created ? 'queued' : 'exists';
}

/* ---------------- 管理者問題（2026/11/11 管理者） ---------------- */
// 每日複核要管理者決定的事寫在「管理者問題」分頁，附雲端預想的 2–4 個回答選項；這裡推到 LINE：
// 選一個選項或「自訂回答」→ 確認卡 →「確認送出」才寫「管理者裁示」（指示／管理者回答）並觸發雲端，題目改「已回答」。
var LINE_ADMIN_Q_TAB_ = '管理者問題';
var LINE_ADMIN_Q_COLS_ = ['建立時間', '問題ID', '日期', '問題', '背景', '選項', '狀態', '回答', '裁示ID', '更新時間', 'LINE推送'];
function lineAdminQOptions_(r) {
  try { var o = JSON.parse(String(r['選項'] || '[]')); return Array.isArray(o) ? o.map(String).filter(String).slice(0, 4) : []; } catch (e) { return []; }
}
function lineAdminQuestions_(state) {
  var book = lineAdminBook_();
  if (!book) { return []; }
  return lineAdminReadTab_(book, LINE_ADMIN_Q_TAB_, '').filter(function (r) { return r['問題ID'] && (!state || r['狀態'] === state); });
}
/** 純函式：一題一張卡；選項各一顆按鈕，最後一顆「自訂回答」。 */
function lineAdminQuestionBubble_(r) {
  var opts = lineAdminQOptions_(r), id = encodeURIComponent(r['問題ID']);
  var marks = ['①', '②', '③', '④'];
  return lineAdminBubble_(fxHeader_('要你決定・' + (lineMd_(r['日期']) || r['日期']), lineAdminCut_(r['問題'], LINE_ADMIN_FULL_), LINE_ADMIN_SCALE_.red), [
    lineAdminLine_('問題', lineAdminCut_(r['問題'], LINE_ADMIN_FULL_)),
    lineAdminLine_('背景', lineAdminCut_(r['背景'], LINE_ADMIN_FULL_)),
    opts.length ? fxBox_('vertical', opts.map(function (o, i) { return fxText_(marks[i] + ' ' + o, { size: 'sm', color: LINE_C_.ink, wrap: true }); }), { spacing: 'sm' }) : null,
    fxNote_('選一個或按「自訂回答」自己寫；送出前會再給你確認。')
  ].filter(Boolean), opts.map(function (o, i) {
    return fxBtn_(linePb_(lineClip_(marks[i] + ' ' + o, 20), 'a=qpick&q=' + id + '&o=' + i, '選 ' + marks[i] + ' ' + lineClip_(o, 30)), i === 0 ? undefined : 'secondary');
  }).concat([fxBtn_(linePb_('自訂回答', 'a=qcustom&q=' + id, '自訂回答'), 'link')]));
}
function lineAdminQuestionsFlex_(rows) {
  if (!rows.length) { return null; }
  var bubbles = rows.slice(0, 10).map(lineAdminQuestionBubble_);
  return { type: 'flex', altText: lineClip_('要你決定 ' + rows.length + ' 件事：' + rows.map(function (r) { return r['問題']; }).join('；'), 400),
           contents: bubbles.length > 1 ? { type: 'carousel', contents: bubbles } : bubbles[0] };
}
function lineAdminQuestionById_(qid) {
  return lineAdminQuestions_('').filter(function (r) { return r['問題ID'] === qid; })[0] || null;
}
/** 回答的確認卡；draft 帶 qid，確認送出時把題目改成已回答。 */
function lineAdminAnswerConfirm_(uid, q, answer) {
  var said = lineClip_(String(answer || '').trim(), 400);
  var draft = { id: 'R' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100),
                date: lineFmtDay_(q['日期']), code: '', name: '管理者回答', cat: '指示', said: said, qid: q['問題ID'],
                text: lineClip_('回答複核問題 ' + q['問題ID'] + '：' + q['問題'] + '\n管理者回答：' + said, 800) };
  CacheService.getScriptCache().put('line_rule_draft_' + uid, JSON.stringify(draft), 900);
  return [lineFlex_('送給雲端・回答複核問題：' + lineAdminCut_(said, 60), lineAdminBubble_(
    fxHeader_('送給雲端・回答複核問題', '對應 ' + (lineMd_(draft.date) || draft.date) + ' 的複核', '#0A4A3C'),
    [lineAdminLine_('問題', lineAdminCut_(q['問題'], LINE_ADMIN_FULL_)), lineAdminLine_('你的回答', lineAdminCut_(said, LINE_ADMIN_FULL_)),
     fxNote_('送出後雲端會讀那天的原稿與說明重點，照你的回答確認目前說法要怎麼調整：能改的改網站並讀回，屬於規則的記給週五檢討。接手與結果都會在這裡回報。')],
    [fxBtn_(linePb_('確認送出', 'a=ruleok&k=' + encodeURIComponent(draft.id), '確認送出回答')),
     fxBtn_(linePb_('改選', 'a=qshow&q=' + encodeURIComponent(q['問題ID']), '改選'), 'secondary'),
     fxBtn_(linePb_('取消', 'a=ruleno&k=' + encodeURIComponent(draft.id), '取消這個回答'), 'link')]))];
}
function lineFmtDay_(d) { var s = String(d || '').replace(/-/g, '/'); var m = s.match(/^(\d{4})\/(\d{1,2})\/(\d{1,2})/); return m ? m[1] + '/' + ('0' + m[2]).slice(-2) + '/' + ('0' + m[3]).slice(-2) : s; }
function lineAdminQPickReply_(uid, qid, idx) {
  var q = lineAdminQuestionById_(qid);
  if (!q) { return [lineText_('找不到這一題，可能已被刪除。', lineAdminQuick_())]; }
  if (q['狀態'] !== '待回答') { return [lineText_('這一題已經' + q['狀態'] + (q['回答'] ? '（你的回答：' + lineClip_(q['回答'], 40) + '）' : '') + '。', lineAdminQuick_())]; }
  var opt = lineAdminQOptions_(q)[Number(idx)];
  if (!opt) { return [lineText_('這個選項不存在，請重新選。', lineAdminQuick_())]; }
  return lineAdminAnswerConfirm_(uid, q, opt);
}
function lineAdminQCustomReply_(uid, qid) {
  var q = lineAdminQuestionById_(qid);
  if (!q || q['狀態'] !== '待回答') { return [lineText_('這一題已經處理過或找不到了。', lineAdminQuick_())]; }
  CacheService.getScriptCache().put('line_q_ctx_' + uid, qid, 1800);
  return [lineText_('請直接輸入你對這一題的回答：\n「' + lineClip_(q['問題'], 80) + '」\n送出前會再給你確認。', lineAdminQuick_())];
}
function lineAdminQShowReply_(qid) {
  var q = lineAdminQuestionById_(qid);
  return q ? [lineAdminQuestionsFlex_([q])] : [lineText_('找不到這一題。', lineAdminQuick_())];
}
/** 「自訂回答」之後管理者打的下一句當作回答；回 null 表示沒有在等回答。 */
function lineAdminQAnswerTyped_(uid, said) {
  var cache = CacheService.getScriptCache(), qid = cache.get('line_q_ctx_' + uid);
  if (!qid || !String(said || '').trim()) { return null; }
  cache.remove('line_q_ctx_' + uid);
  var q = lineAdminQuestionById_(qid);
  return q && q['狀態'] === '待回答' ? lineAdminAnswerConfirm_(uid, q, said) : null;
}
/** 2026/11/11（管理者）：沒按按鈕、直接打「1」「選1」「①」「維持觀望不碰」也算選了那個選項。
    有多題待回答時，數字指最近推送的那一題；寫選項文字時找得到的那一題。回 null 表示不是在回答。 */
function lineAdminQPickFromText_(said, open) {
  var flat = String(said || '').replace(/[\s　]+/g, '').replace(/[１-４]/g, function (c) { return String.fromCharCode(c.charCodeAt(0) - 0xFEE0); });
  if (!flat || flat.length > 40 || !open || !open.length) { return null; }
  var nums = { '1': 0, '2': 1, '3': 2, '4': 3, '①': 0, '②': 1, '③': 2, '④': 3, '一': 0, '二': 1, '三': 2, '四': 3 };
  var latest = open.slice().sort(function (a, b) { return String(b['LINE推送'] || b['建立時間'] || '').localeCompare(String(a['LINE推送'] || a['建立時間'] || '')); })[0];
  var m = flat.match(/^(?:我)?(?:要)?(?:選|選擇)?(?:第)?([1-4①②③④一二三四])(?:個|號|項|個選項)?(?:[。.!！、:：]|$)/) ||
          flat.match(/^(?:我)?(?:選|選擇)?([1-4①②③④])[、.:：]?(.{2,})$/);
  if (m) {
    var idx = nums[m[1]], opts = lineAdminQOptions_(latest);
    if (opts[idx] !== undefined && (!m[2] || opts[idx].replace(/\s+/g, '').indexOf(m[2].slice(0, 4)) >= 0)) { return { q: latest, option: opts[idx] }; }
  }
  if (flat.length < 3) { return null; }
  for (var i = 0; i < open.length; i++) {
    var o = lineAdminQOptions_(open[i]);
    for (var j = 0; j < o.length; j++) {
      var core = o[j].replace(/\s+/g, '').replace(/[（(].*$/, '');
      if (core.length >= 3 && (flat === core || flat.indexOf(core) >= 0 || o[j].replace(/\s+/g, '').indexOf(flat) === 0)) { return { q: open[i], option: o[j] }; }
    }
  }
  return null;
}
function lineAdminQAnswerByText_(uid, said) {
  var flat = String(said || '').replace(/\s+/g, '');
  if (!flat || flat.length > 40) { return null; }
  var hit = lineAdminQPickFromText_(said, lineAdminQuestions_('待回答'));
  return hit ? lineAdminAnswerConfirm_(uid, hit.q, hit.option) : null;
}
/** 管理者模式下規則與第一關都接不住的句子：留在管理者端回覆，絕不落到使用者端的「不在服務範圍」。 */
function lineAdminNotSureReply_() {
  var open = [];
  try { open = lineAdminQuestions_('待回答'); } catch (e) { open = []; }
  return [lineText_('這句我還不確定你要做什麼。' + (open.length ? '要回答「要你決定」的題目，可以按卡片上的選項，或直接輸入 1、2、3。' : '') +
    '也可以按下面的按鈕，或換個說法，例如「待確認的明細」「鴻海為什麼是邊界」「行程指的是勤誠，請改」。', lineAdminQuick_())];
}
/** 確認送出後：題目改成已回答，記下回答與裁示ID。 */
function lineAdminQuestionMark_(qid, answer, rulingId) {
  var book = lineAdminBook_();
  var sh = book && book.getSheetByName(LINE_ADMIN_Q_TAB_);
  if (!sh) { return false; }
  var v = sh.getDataRange().getValues(), head = v[0].map(String), now = lineNow_();
  for (var i = 1; i < v.length; i++) {
    if (String(v[i][head.indexOf('問題ID')]) !== qid) { continue; }
    var set = { '狀態': '已回答', '回答': answer, '裁示ID': rulingId, '更新時間': now };
    Object.keys(set).forEach(function (k) { var c = head.indexOf(k); if (c >= 0) { sh.getRange(i + 1, c + 1).setValue(set[k]); } });
    return true;
  }
  return false;
}
/** 五分鐘排程：新的待回答題目推給開著管理者模式的帳號（每題只推一次，08:00–23:30）。 */
function lineAdminQuestionTick_() {
  var hhmm = Number(Utilities.formatDate(new Date(), 'Asia/Taipei', 'HHmm'));
  if (hhmm < 800 || hhmm > 2330) { return 'window'; }
  if (!lineAdminPushUids_().length) { return 'no-admin'; }   // 全部暫停：題目維持未推送，誰先開啟通知就補送
  var book = lineAdminBook_(), sh = book && book.getSheetByName(LINE_ADMIN_Q_TAB_);
  if (!sh) { return 'no-tab'; }
  var fresh = lineAdminReadTab_(book, LINE_ADMIN_Q_TAB_, '').filter(function (r) { return r['問題ID'] && r['狀態'] === '待回答' && !String(r['LINE推送'] || '').trim(); });
  if (!fresh.length) { return 'none'; }
  var ids = fresh.map(function (r) { return r['問題ID']; });
  var q = lineQueue_({ id: 'admin-q|' + ids.join(',').slice(0, 120), kind: 'admin', date: todayStr_(), source: '管理者問題 ' + ids.join(','),
    expiresAt: Date.now() + 12 * 3600 * 1000, messages: [lineAdminQuestionsFlex_(fresh)] });
  var col = LINE_ADMIN_Q_COLS_.indexOf('LINE推送') + 1, head = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0].map(String);
  col = head.indexOf('LINE推送') + 1 || col;
  var stamp = lineNow_();
  fresh.forEach(function (r) { sh.getRange(r._row, col).setValue(stamp); });
  if (q.created) { lineDeliverTick_({ only: q.id, budgetMs: 30000 }); }
  return { pushed: ids.length };
}

/* ---------------- 雲端對話（2026/11/11 管理者：Claude 改在雲端執行並回傳，不付 API 費用） ---------------- */
// 管理者模式下規則接不住的句子，不再用 Gemini 猜：寫一列「管理者裁示」（裁示分類「對話」）並觸發雲端 Claude 排程，
// 立刻回「已交給雲端」；雲端讀複核紀錄、原稿後回答（已記錄），要改東西時只提出做法（待確認），
// Apps Script 每分鐘檢查一次，把答案或「確認送出」卡推回 LINE；按確認才轉成指示交給雲端套用。
var LINE_ADMIN_CHAT_TRIES_ = 15;   // 送出後最多連續檢查 15 分鐘，之後交回五分鐘排程
/* 2026/11/11（管理者）：送雲端前先確認文字。管理者打錯字或語音聽錯（例如「天帶」其實是「今天待確認」）時，
   先用 Gemini 只做錯字與同音字修正（不改意思、不補內容），出「送給雲端前確認」卡：照修正送出／用原句送出／重新輸入。 */
var LINE_ADMIN_TERMS_ = ['今天', '昨天', '待確認', '待裁示', '邊界', '複核錯', '明確錯誤', '稽核', '複核', '裁示', '已修正', '只記錄',
  '觀望注意', '觀望不碰', '會員持股', '買入', '賣出', '說明重點', '盤勢總覽', '教學重點', '原稿', '逐字稿'];
/** 純函式：常見的語音／同音錯字先用規則修（模型失敗時也有基本修正）。 */
function lineAdminFixCommonTypos_(text) {
  return String(text || '')
    .replace(/(管理者|管理員|要|待|需要)才是/g, '$1裁示').replace(/複合錯/g, '複核錯').replace(/(?:每日|今日|今天)?季核|稽合/g, function (m) { return m.replace(/季核|稽合/, '稽核'); })
    .replace(/每日季(?!核)/g, '每日稽核').replace(/帶確認/g, '待確認').replace(/帶裁示/g, '待裁示').replace(/便捷(?=的|項|列)/g, '邊界');
}
/** 純函式：很短又看不懂的句子（例如「天帶」）先把同音字還原（帶代袋戴→待、才是→裁示、季集→稽、合→核），
    再對管理者常問的句子找最像的一句。找不到回 ''。 */
var LINE_ADMIN_GUESS_ = [
  { keys: ['待確認', '確認'], text: '今天待確認的明細是什麼？' },
  { keys: ['待裁示', '裁示', '要我決定', '決定'], text: '今天有哪些要我裁示的？' },
  { keys: ['稽核', '複核', '結果'], text: '今天的稽核結果是什麼？' },
  { keys: ['邊界'], text: '今天的邊界有哪些？' },
  { keys: ['複核錯', '判錯'], text: '今天的複核錯有哪些？' },
  { keys: ['明確錯誤', '錯誤'], text: '今天的明確錯誤改了什麼？' },
  { keys: ['進度', '處理到哪'], text: '我的裁示處理到哪了？' }
];
function lineAdminGuessShort_(text) {
  var t = String(text || '').replace(/[\s，,。.！!？?～~、…]+/g, '');
  if (!t || t.length > 8) { return ''; }
  var n = t.replace(/[帶代袋戴呆]/g, '待').replace(/才是|才式|裁是/g, '裁示').replace(/[季集計]/g, '稽').replace(/[合和何]/g, '核')
           .replace(/便捷|編界|變界/g, '邊界').replace(/[去取]認|確人/g, '確認');
  var best = '', score = 0;
  LINE_ADMIN_GUESS_.forEach(function (g) {
    var sc = 0;
    g.keys.forEach(function (k) {
      if (n.indexOf(k) >= 0) { sc = Math.max(sc, k.length * 2); }
      else { var hit = k.split('').filter(function (c) { return n.indexOf(c) >= 0; }).length; if (hit) { sc = Math.max(sc, hit); } }
    });
    if (sc > score) { score = sc; best = g.text; }
  });
  return score >= 1 ? best : '';
}
/** 錯字修正：先規則，再請 Gemini 只修錯字（不改意思）。回 { text, clear, note }。 */
function lineAdminFixText_(said) {
  var r = lineAdminFixTextRaw_(said);
  // 2026/11/11：「天帶」這類很短的語音殘句，模型常原樣奉還；規則找得到最像的常用問句就改用它，並標成不確定讓管理者確認
  if (r.text === lineAdminFixCommonTypos_(String(said || '').trim()) && String(said || '').replace(/\s+/g, '').length <= 8) {
    var guess = lineAdminGuessShort_(said);
    if (guess && guess !== r.text) { return { text: guess, clear: false, note: '原句太短，猜你要問這個' }; }
  }
  return r;
}
function lineAdminFixTextRaw_(said) {
  var base = lineAdminFixCommonTypos_(said), names = [];
  try { var d = lineAdminReviewData_(todayStr_(), true); names = (d && d.rows || []).map(function (r) { return r['名稱']; }).filter(String).slice(0, 30); } catch (e) { names = []; }
  if (typeof callGemini_ !== 'function') { return { text: base, clear: true, note: base !== said ? '修正常見錯字' : '' }; }
  try {
    var sys = '你只負責修正網站管理者 LINE 訊息裡的錯字、同音字與語音輸入錯誤，不改意思、不補新內容、不回答問題。' +
      '常用詞：' + LINE_ADMIN_TERMS_.join('、') + '；今天複核提到的股票：' + (names.join('、') || '（無）') + '。' +
      '只回 JSON：{"text":"修正後的完整句子","clear":true 或 false,"note":"改了什麼，20 字內，沒改就空字串"}。' +
      '句子太短或看不出要做什麼時 clear=false，text 寫你最可能的意思（例如「天帶」→「今天待確認的有哪些？」）。';
    var out = JSON.parse(String(callGemini_(sys, String(base).slice(0, 300), { json: true, maxOut: 400, thinkingLevel: 'low', maxWaitMs: 15000, singleAttempt: true }) || '{}'));
    var text = lineClip_(String(out.text || '').trim(), 400) || base;
    return { text: text, clear: out.clear !== false, note: lineClip_(String(out.note || ''), 40) };
  } catch (e) {
    return { text: base, clear: String(base).replace(/\s+/g, '').length >= 6, note: base !== said ? '修正常見錯字' : '' };
  }
}
function lineAdminCloudChat_(uid, said) {
  var text = lineClip_(String(said || '').trim(), 500);
  if (!text) { return null; }
  if (!lineProp_('CLAUDE_RULING_FIRE_URL')) { return null; }   // 雲端觸發沒設定：交回原本的處理
  if (!lineAdminBook_()) { return null; }                         // 複核紀錄讀不到：寫不進對話列，交回原本的處理
  var fix = lineAdminFixText_(text);
  var draft = { id: 'D' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100),
                said: text, fixed: fix.text, clear: fix.clear, note: fix.note };
  CacheService.getScriptCache().put('line_chat_draft_' + uid, JSON.stringify(draft), 900);
  return [lineAdminChatPrecheckFlex_(draft)];
}
/** 純函式：「送給雲端前確認」卡。 */
function lineAdminChatPrecheckFlex_(d) {
  var changed = d.fixed && d.fixed !== d.said, k = encodeURIComponent(d.id);
  var lost = !changed && d.clear === false;   // 看不懂、也猜不到：不送雲端，給重新輸入與常用按鈕
  var btns = changed
    ? [fxBtn_(linePb_('照這句送出', 'a=chatsend&k=' + k + '&v=1', '照修正後的句子送出')), fxBtn_(linePb_('用原句送出', 'a=chatsend&k=' + k + '&v=0', '用原句送出'), 'secondary')]
    : lost ? [fxBtn_(linePb_('看待確認', 'a=adminsev&s=' + encodeURIComponent('待確認'), '看待確認'), 'secondary'),
              fxBtn_(linePb_('看待裁示', 'a=adminpending', '看待裁示'), 'secondary')]
    : [fxBtn_(linePb_('送出', 'a=chatsend&k=' + k + '&v=0', '送出給雲端'))];
  btns.push(fxBtn_(linePb_('重新輸入', 'a=chatretype', '重新輸入'), lost ? 'primary' : 'link'));
  return lineFlex_('送給雲端前確認：' + lineAdminCut_(changed ? d.fixed : d.said, 60), lineAdminBubble_(
    fxHeader_('送給雲端前確認一下', changed ? '我幫你修了錯字' : '確認這句沒打錯', '#0A4A3C'),
    [lineAdminLine_('你輸入', lineAdminCut_(d.said, LINE_ADMIN_FULL_)),
     changed ? lineAdminLine_('我理解成', lineAdminCut_(d.fixed, LINE_ADMIN_FULL_) + (d.note ? '（' + d.note + '）' : '')) : null,
     d.clear === false ? fxText_(lost ? '這句我看不懂，先不送雲端；請按「重新輸入」打完整一點，或用下面的按鈕。' : '這句我不太確定意思；請確認上面的理解再送出，不對就按「重新輸入」。', { size: 'sm', color: LINE_C_.amber, wrap: true }) : null,
     fxNote_('送出後交給雲端 Claude 讀複核紀錄與原稿回答（約 1–3 分鐘）；要改網站時它會再給你確認卡。')].filter(Boolean), btns));
}
function lineAdminChatRetypeReply_(uid) {
  CacheService.getScriptCache().remove('line_chat_draft_' + uid);
  return [lineText_('好，請重新輸入，打完整一點，例如「今天待確認的明細是什麼」「鴻海為什麼是邊界」。', lineAdminQuick_())];
}
/** 「照這句送出／用原句送出」：寫一列「對話」、觸發雲端。v=1 用修正後的句子（附原輸入）。 */
function lineAdminChatSend_(uid, key, v) {
  var cache = CacheService.getScriptCache(), d = null;
  try { d = JSON.parse(cache.get('line_chat_draft_' + uid) || 'null'); } catch (e) { d = null; }
  if (!d || d.id !== key) { return [lineText_('這句已逾時或已送出過，請重新輸入。', lineAdminQuick_())]; }
  cache.remove('line_chat_draft_' + uid);
  var text = String(v) === '1' && d.fixed && d.fixed !== d.said ? d.fixed + '（原輸入：' + d.said + '）' : d.said;
  return lineAdminCloudChatSubmit_(uid, text) || [lineText_('複核紀錄暫時讀不到，沒有送出；請稍後再試。', lineAdminQuick_())];
}
function lineAdminCloudChatSubmit_(uid, said) {
  var text = lineClip_(String(said || '').trim(), 600);
  var book = lineAdminBook_();
  if (!book) { return null; }
  var day = '';
  try { var d = lineAdminReviewData_(todayStr_(), true); day = d ? d.day : ''; } catch (e) { day = ''; }
  var id = 'C' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100);
  var now = lineNow_(), sh = lineAdminRuleSheet_(book);
  var row = { '建立時間': now, '裁示ID': id, '日期': day || todayStr_(), '代號': '', '名稱': '管理者對話', '裁示分類': '對話', '管理者說明': text,
              '來源': 'LINE', '管理者': lineMask_(uid), '狀態': '待處理', '分支': '', '結果': '', '更新時間': now, 'LINE回報': '' };
  withLock_(function () {
    sh.getRange(Math.max(sh.getLastRow(), 1) + 1, 1, 1, LINE_ADMIN_RULE_COLS_.length).setValues([LINE_ADMIN_RULE_COLS_.map(function (k) { return row[k]; })]);
  });
  lineSetProp_('LINE_RULE_OPEN', '1');
  var fired = lineAdminFire_([id]);
  lineAdminFastTickSchedule_(true);
  return [lineText_(fired.ok ? '已交給雲端 Claude：「' + lineAdminCut_(text, 40) + '」\n讀複核紀錄與原稿後回覆到這裡（約 1–3 分鐘）。要改網站的話，它會先給你確認卡，按「確認送出」才會改。'
    : '已記下，但雲端觸發暫時失敗（' + fired.reason + '）；每分鐘會再試，回覆一樣會送到這裡。', lineAdminQuick_())];
}
/** 每分鐘檢查一次雲端回覆（只在有待處理的裁示或對話時），最多 LINE_ADMIN_CHAT_TRIES_ 次。 */
function lineAdminFastTickSchedule_(reset) {
  try {
    if (reset) { lineSetProp_('LINE_CHAT_TRIES', '0'); }
    ScriptApp.getProjectTriggers().forEach(function (t) { if (t.getHandlerFunction() === 'lineAdminFastTick_') { ScriptApp.deleteTrigger(t); } });
    ScriptApp.newTrigger('lineAdminFastTick_').timeBased().after(60 * 1000).create();
  } catch (e) { Logger.log('雲端對話追蹤排程失敗：' + e); }
}
function lineAdminFastTick_() {
  var tries = Number(lineProp_('LINE_CHAT_TRIES') || 0) + 1;
  lineSetProp_('LINE_CHAT_TRIES', String(tries));
  var res = null;
  try { res = lineAdminRulingTick_(); } catch (e) { Logger.log('雲端對話追蹤失敗：' + e); }
  var open = lineProp_('LINE_RULE_OPEN') === '1';
  if (open && tries < LINE_ADMIN_CHAT_TRIES_) { lineAdminFastTickSchedule_(false); }
  else { try { ScriptApp.getProjectTriggers().forEach(function (t) { if (t.getHandlerFunction() === 'lineAdminFastTick_') { ScriptApp.deleteTrigger(t); } }); } catch (e2) {} }
  return res;
}
/* 2026/11/11（管理者）：雲端的回答用卡片呈現，一點一張。雲端把 --note 寫成 JSON：
   {"summary":"一句總結","items":[{"type":"待確認","title":"…","status":"已修正","detail":"…","ref":"差異明細第87列","date":"2026/11/11","code":"2317","qid":"Q…"}]}
   type 決定顏色；有 code 且還沒處理的可「裁示這一檔」，有 qid 的可「看這一題」。不是 JSON 就照舊用文字。 */
// 雲端卡片的類型也併進同一組四色：要處理的偏紅、沒問題的偏綠
var LINE_ADMIN_ITEM_TYPES_ = {
  '明確錯誤': LINE_ADMIN_SCALE_.deepRed, '提醒': LINE_ADMIN_SCALE_.deepRed,
  '待確認': LINE_ADMIN_SCALE_.red, '問題': LINE_ADMIN_SCALE_.red,
  '邊界': LINE_ADMIN_SCALE_.green, '候選': LINE_ADMIN_SCALE_.green, '資訊': LINE_ADMIN_SCALE_.green,
  '複核錯': LINE_ADMIN_SCALE_.deepGreen, '已修正': LINE_ADMIN_SCALE_.deepGreen, '裁示': LINE_ADMIN_SCALE_.deepGreen
};
/** 純函式：結果欄若是卡片 JSON 就回物件，否則 null。 */
function lineAdminParseCards_(text) {
  var t = String(text || '').trim();
  if (t.charAt(0) !== '{') { return null; }
  try {
    var o = JSON.parse(t);
    if (!o || (!o.summary && !(o.items && o.items.length))) { return null; }
    o.items = (Array.isArray(o.items) ? o.items : []).filter(function (it) { return it && (it.title || it.detail); }).slice(0, 9);
    return o;
  } catch (e) { return null; }
}
/** 純函式：一點一張卡。 */
function lineAdminCardBubble_(it, day) {
  var type = LINE_ADMIN_ITEM_TYPES_[it.type] ? it.type : '資訊', color = LINE_ADMIN_ITEM_TYPES_[type];
  var code = String(it.code || '').trim(), btns = [];
  if (/^\d{4,6}[A-Z]?$/.test(code) && !/已修正|已處理|已記錄|只記錄/.test(String(it.status || ''))) {
    btns.push(fxBtn_(linePb_('裁示這一檔', 'a=rulepick&d=' + encodeURIComponent(it.date || day || '') + '&c=' + encodeURIComponent(code) + '&n=' + encodeURIComponent(it.name || ''), '裁示 ' + (it.name || '') + ' ' + code)));
  }
  if (it.qid) { btns.push(fxBtn_(linePb_('看這一題', 'a=qshow&q=' + encodeURIComponent(it.qid), '看這一題'), 'secondary')); }
  return lineAdminBubble_(fxHeader_(type + (it.status ? '・' + lineAdminCut_(it.status, 12) : ''), lineAdminCut_(it.title || it.detail, LINE_ADMIN_FULL_), color), [
    it.detail ? fxText_(lineAdminCut_(it.detail, LINE_ADMIN_FULL_), { size: 'sm', color: LINE_C_.ink, wrap: true }) : null,
    it.ref ? fxNote_('依據：' + lineAdminCut_(it.ref, LINE_ADMIN_FULL_)) : null
  ].filter(Boolean), btns);
}
/** 純函式：卡片 JSON → 一則 carousel（摘要卡＋每點一張）。 */
function lineAdminCardsMsg_(r, cards) {
  var ask = lineAdminCut_(r['管理者說明'], LINE_ADMIN_FULL_), day = lineFmtDay_(r['日期']);
  var count = {};
  cards.items.forEach(function (it) { var k = LINE_ADMIN_ITEM_TYPES_[it.type] ? it.type : '資訊'; count[k] = (count[k] || 0) + 1; });
  var chips = Object.keys(count).map(function (k) { return lineAdminChip_(k + ' ' + count[k], LINE_ADMIN_ITEM_TYPES_[k]); });
  var head = lineAdminBubble_(fxHeader_('雲端 Claude 回覆', ask, '#0A4A3C'), [
    fxText_(lineAdminCut_(cards.summary || '共 ' + cards.items.length + ' 點', LINE_ADMIN_FULL_), { size: 'sm', color: LINE_C_.ink, wrap: true }),
    chips.length ? fxBox_('horizontal', chips.slice(0, 3), { spacing: 'sm', margin: 'md' }) : null,
    chips.length > 3 ? fxBox_('horizontal', chips.slice(3, 6), { spacing: 'sm', margin: 'sm' }) : null,
    cards.items.length ? fxNote_('往右滑看每一點；顏色＝類型。') : null
  ].filter(Boolean), []);
  var bubbles = [head].concat(cards.items.map(function (it) { return lineAdminCardBubble_(it, day); }));
  var msg = { type: 'flex', altText: lineClip_('雲端 Claude 回覆「' + ask + '」：' + (cards.summary || ''), 400),
              contents: bubbles.length > 1 ? { type: 'carousel', contents: bubbles } : head };
  msg.quickReply = { items: lineAdminQuick_().map(function (a) { return { type: 'action', action: a }; }) };
  return msg;
}
/** 純函式：雲端對話的結果 → LINE 訊息。已記錄＝卡片（JSON）或文字回答；待確認＝雲端提出的做法＋確認卡。 */
function lineAdminChatResultMsgs_(rows) {
  return (rows || []).slice(0, 4).map(function (r) {
    var ask = lineAdminCut_(r['管理者說明'], LINE_ADMIN_FULL_), ans = String(r['結果'] || '').trim();
    var cards = lineAdminParseCards_(ans);
    if (cards && r['狀態'] !== '待確認' && r['狀態'] !== '失敗') { return lineAdminCardsMsg_(r, cards); }
    if (cards) { ans = cards.summary || cards.items.map(function (it) { return it.title + '：' + (it.detail || ''); }).join('；'); }
    if (r['狀態'] === '待確認') {
      var id = encodeURIComponent(r['裁示ID']);
      return lineFlex_('雲端理解你要：' + lineAdminCut_(ans, 60), lineAdminBubble_(
        fxHeader_('雲端 Claude・請確認', '要改之前先跟你確認', '#0A4A3C'),
        [lineAdminLine_('你說', lineAdminCut_(r['管理者說明'], LINE_ADMIN_FULL_)), lineAdminLine_('雲端理解你要', lineAdminCut_(ans, LINE_ADMIN_FULL_)),
         fxNote_('按「確認送出」後雲端照這個做法讀原稿修改並讀回，接手與結果都會回報；不對就按取消再說一次。')],
        [fxBtn_(linePb_('確認送出', 'a=chatok&r=' + id, '確認送出')), fxBtn_(linePb_('取消', 'a=chatno&r=' + id, '取消'), 'link')]));
    }
    if (r['狀態'] === '失敗') { return lineText_('雲端沒能處理「' + ask + '」：' + (ans || '原因未寫') + '\n可以換個說法再試一次。', lineAdminQuick_()); }
    return lineText_('雲端 Claude 回覆「' + ask + '」：\n\n' + (ans || '（雲端沒有寫內容）'), lineAdminQuick_());
  });
}
function lineAdminChatRow_(id) {
  var book = lineAdminBook_();
  if (!book) { return null; }
  return lineAdminReadTab_(book, LINE_ADMIN_RULE_TAB_, '').filter(function (r) { return r['裁示ID'] === id; })[0] || null;
}
function lineAdminChatSetState_(row, state) {
  var book = lineAdminBook_(), sh = book && lineAdminRuleSheet_(book);
  if (!sh || !row) { return; }
  var c = LINE_ADMIN_RULE_COLS_.indexOf('狀態') + 1, u = LINE_ADMIN_RULE_COLS_.indexOf('更新時間') + 1;
  sh.getRange(row._row, c).setValue(state); sh.getRange(row._row, u).setValue(lineNow_());
}
/** 「確認送出」：雲端提出的做法轉成一則指示交給雲端套用。 */
function lineAdminChatOkReply_(uid, id) {
  var r = lineAdminChatRow_(id);
  if (!r || r['裁示分類'] !== '對話') { return [lineText_('找不到這則對話。', lineAdminQuick_())]; }
  if (r['狀態'] !== '待確認') { return [lineText_('這則已經' + r['狀態'] + '，不用再確認。', lineAdminQuick_())]; }
  var draft = { id: 'R' + Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyyMMddHHmmss') + Math.floor(Math.random() * 900 + 100),
                date: lineFmtDay_(r['日期']), code: '', name: '管理者指示', cat: '指示', said: r['管理者說明'],
                text: lineClip_(r['管理者說明'] + '\n〔雲端理解，管理者已確認，原話為準〕' + r['結果'], 800) };
  CacheService.getScriptCache().put('line_rule_draft_' + uid, JSON.stringify(draft), 900);
  lineAdminChatSetState_(r, '已轉交');
  var out = lineAdminRuleOk_(uid, draft.id);
  lineAdminFastTickSchedule_(true);
  return out;
}
function lineAdminChatNoReply_(id) {
  var r = lineAdminChatRow_(id);
  if (r && r['狀態'] === '待確認') { lineAdminChatSetState_(r, '已取消'); }
  return [lineText_('已取消，網站不會改。要的話換個說法再說一次。', lineAdminQuick_())];
}

/* ---------------- 管理者通知：每週流程檢討結果卡（2026/11/14 管理者） ---------------- */
// 管理者：「每週確定定義問題之後 pipeline 要同步更新；審核結果用卡片寄給 LINE，要管理者指示的在卡片中提出，
// 善用卡片篇幅，控制視覺化，讓管理者在手機 LINE 上操作方便。」
// scripts/weekly_review/notify.py 每次週檢討跑完寫一列「管理者通知」（內容是 JSON），這裡五分鐘內推成一組輪播卡：
//   ① 結論（合併了沒、本週改了什麼）② 重播每一天 ③ 網站線上驗收 ④ 要你決定（選項題由「管理者問題」另推、附按鈕）
var LINE_ADMIN_NOTICE_TAB_ = '管理者通知';
var LINE_ADMIN_NOTICE_ICON_ = { pass: '✓', infra: '⚠', fail: '✗' };
var LINE_ADMIN_NOTICE_COLOR_ = { pass: '#1E7B4F', infra: '#8A5A00', fail: '#9B1C1C' };

function lineAdminUri_(label, uri) { return { type: 'uri', label: lineClip_(label, 20), uri: String(uri) }; }

/** 純函式：一列狀態（左邊大符號、右邊兩行字），重播日與驗收項目共用。 */
function lineAdminStatusRow_(status, title, note) {
  var c = LINE_ADMIN_NOTICE_COLOR_[status] || LINE_C_.muted;
  return fxBox_('horizontal', [
    fxText_(LINE_ADMIN_NOTICE_ICON_[status] || '•', { size: 'lg', weight: 'bold', color: c, flex: 0, gravity: 'top' }),
    fxBox_('vertical', [fxText_(title, { size: 'sm', weight: 'bold', color: LINE_C_.ink }),
                        note ? fxText_(note, { size: 'xs', color: LINE_C_.muted }) : null], { flex: 1, spacing: 'xs' })
  ], { spacing: 'md' });
}

/** 純函式：每週檢討通知（notify.py 的 build_card）→ 輪播卡。 */
function lineAdminWeeklyFlex_(c) {
  var day = lineMd_(c.date) || c.date, merged = !!c.merged;
  var days = c.days || [], passN = days.filter(function (d) { return d.status === 'pass'; }).length;
  var live = c.live || { total: 0, ok: 0, problems: [] };
  var buttons = [c.reportUrl ? fxBtn_(lineAdminUri_('看本週報告', c.reportUrl)) : null,
                 c.runUrl ? fxBtn_(lineAdminUri_('看執行紀錄', c.runUrl), 'secondary') : null].filter(Boolean);
  var summary = lineAdminBubble_(fxHeader_('每週流程檢討・' + day, c.headline || (merged ? '已合併' : '未合併'),
      merged ? LINE_ADMIN_SCALE_.deepGreen : LINE_ADMIN_SCALE_.deepRed), [
    fxBox_('horizontal', [
      lineAdminChip_('守門 ' + (c.gate || '—'), c.gate === '通過' ? LINE_ADMIN_SCALE_.green : LINE_ADMIN_SCALE_.red),
      lineAdminChip_('離線 ' + (c.offline || '—'), c.offline === '通過' ? LINE_ADMIN_SCALE_.green : LINE_ADMIN_SCALE_.red),
      lineAdminChip_('重播 ' + passN + '/' + days.length, passN === days.length ? LINE_ADMIN_SCALE_.green : LINE_ADMIN_SCALE_.red)
    ], { spacing: 'sm' }),
    lineAdminLine_('流程程式', merged ? '已合併到 main' + (c.mergedSha ? '（' + c.mergedSha + '）' : '') + '，明天的每日流程開始用新規則'
                                       : '還在分支上，網站的每日流程仍用上週的規則'),
    (c.changes || []).length ? fxText_('本週改了什麼', { size: 'xxs', color: LINE_C_.muted }) : null,
    (c.changes || []).length ? fxBox_('vertical', c.changes.slice(0, 6).map(function (t) { return fxBullet_(t); }), { spacing: 'xs' }) : null,
    (c.asks || []).length ? fxText_('⚑ 有 ' + c.asks.length + ' 件要你決定，選項卡接著送到。', { size: 'sm', weight: 'bold', color: LINE_ADMIN_SCALE_.deepRed, wrap: true }) : null,
    fxNote_('重播用 Gemini 約 ' + (c.requests || 0) + ' 次請求；結果也寫在複核紀錄「每週檢討」。')
  ].filter(Boolean), buttons);
  var replay = lineAdminBubble_(fxHeader_('重播・' + day, '本週與保留日，共 ' + days.length + ' 天', LINE_C_.hero),
    (days.length ? days.map(function (d) {
      return lineAdminStatusRow_(d.status, lineMd_(d.date) + '　' + d.role, d.note);
    }) : [fxText_('這一週沒有重播（流程程式沒有改）。', { size: 'sm', color: LINE_C_.ink })]).concat([
      fxNote_('✓ 通過　⚠ Google 服務暫時故障（不是退步）　✗ 這次改動造成的退步')]), []);
  var probs = live.problems || [];
  var verify = lineAdminBubble_(fxHeader_('網站線上驗收・' + day, '本週明確錯誤 ' + live.total + ' 項，網站正確 ' + live.ok + ' 項',
      probs.length ? LINE_ADMIN_SCALE_.red : LINE_ADMIN_SCALE_.green),
    (probs.length ? probs.map(function (p) {
      return lineAdminStatusRow_('fail', lineMd_(p.date) + '　' + (p.name || '') + (p.code ? ' ' + p.code : ''), (p.type || '') + (p.why ? '：' + p.why : ''));
    }) : [lineAdminStatusRow_('pass', '全部正確', '本週檢討列出的每一項，網站現在都是對的。')]), []);
  var bubbles = [summary, replay, verify];
  return { type: 'flex', altText: lineClip_('每週流程檢討 ' + day + '：' + (c.headline || '') + (c.asks && c.asks.length ? '；要你決定 ' + c.asks.length + ' 件' : ''), 400),
           contents: { type: 'carousel', contents: bubbles } };
}

/* 2026/11/26 自主事故處理（scripts/incident/triage.py）：同一小時的事故合併成一則「管理者通知」（種類＝事故），這裡畫成一張卡。
   每件一列：時間、哪個工作、什麼問題、系統怎麼處理（交給下一輪／幾點重跑／等你處理／交雲端修正／已修正）。 */
var LINE_INCIDENT_STATUS_ = { resolve: 'pass', record: 'infra', retry: 'infra', cloud: 'infra', notify: 'fail', stop: 'fail' };
var LINE_INCIDENT_ACT_ = { record: '交給下一輪排程', retry: '自動重跑', cloud: '交雲端修正', notify: '需要你處理', stop: '已停下，需要你處理', resolve: '處理結果' };
function lineAdminIncidentFlex_(c) {
  var items = (c.items || []).slice(-8), need = items.filter(function (x) { return x.decision === 'notify' || x.decision === 'stop'; }).length;
  var rows = items.map(function (x) {
    var note = (LINE_INCIDENT_ACT_[x.decision] || x.decision) + (x.due ? '（' + x.due + '）' : '') + '：' + (x.why || '');
    return lineAdminStatusRow_(LINE_INCIDENT_STATUS_[x.decision] || 'infra', (x.time || '') + '　' + x.workflow + '・' + (x.label || ''), lineClip_(note, 160));
  });
  var withRun = items.filter(function (x) { return x.runUrl; }).pop(), withBranch = items.filter(function (x) { return x.branch; }).pop();
  var buttons = [withRun ? fxBtn_(lineAdminUri_('看執行紀錄', withRun.runUrl)) : null,
                 withBranch ? fxBtn_(lineAdminUri_('看修正分支', 'https://github.com/Lee200202/Stock/compare/main...' + withBranch.branch), 'secondary') : null].filter(Boolean);
  var bubble = lineAdminBubble_(fxHeader_('事故處理・' + (c.hour || '').slice(5) + ' 時', need ? '有 ' + need + ' 件需要你處理' : '系統已自動處理 ' + items.length + ' 件',
      need ? LINE_ADMIN_SCALE_.deepRed : LINE_ADMIN_SCALE_.deepGreen),
    rows.concat([fxNote_('紀錄在複核紀錄「事故紀錄」。自動重跑每個工作每天最多 2 次；雲端修正每天最多 1 件、每週 3 件，通過守門後由你核准合併。')]), buttons);
  return { type: 'flex', altText: lineClip_('事故處理：' + items.map(function (x) { return x.workflow + ' ' + (x.label || ''); }).join('、'), 400), contents: bubble };
}

/** 五分鐘排程：「管理者通知」待推送的列推到管理者 LINE（每列一次）。 */
function lineAdminNoticeTick_() {
  if (!lineAdminPushUids_().length) { return 'no-admin'; }   // 全部暫停：通知維持待推送，誰先開啟通知就補送
  var book = lineAdminBook_(), sh = book && book.getSheetByName(LINE_ADMIN_NOTICE_TAB_);
  if (!sh) { return 'no-tab'; }
  var fresh = lineAdminReadTab_(book, LINE_ADMIN_NOTICE_TAB_, '').filter(function (r) {
    return r['通知ID'] && r['狀態'] === '待推送' && !String(r['LINE推送'] || '').trim();
  });
  if (!fresh.length) { return 'none'; }
  var head = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0].map(String);
  var colPush = head.indexOf('LINE推送') + 1, colState = head.indexOf('狀態') + 1, out = [];
  fresh.slice(0, 3).forEach(function (r) {
    var card = null;
    try { card = JSON.parse(String(r['內容'] || '{}')); } catch (e) { card = null; }
    if (!card || (card.type !== 'weekly' && card.type !== 'incident')) { sh.getRange(r._row, colState).setValue('格式不明'); return; }
    var q = lineQueue_({ id: (card.type === 'incident' ? 'admin-incident|' : 'admin-notice|') + r['通知ID'], kind: 'admin', date: todayStr_(), source: '管理者通知 ' + r['通知ID'],
      expiresAt: Date.now() + 48 * 3600 * 1000, messages: [card.type === 'incident' ? lineAdminIncidentFlex_(card) : lineAdminWeeklyFlex_(card)] });
    sh.getRange(r._row, colPush).setValue(lineNow_());
    sh.getRange(r._row, colState).setValue('已推送');
    if (q.created) { lineDeliverTick_({ only: q.id, budgetMs: 30000 }); }
    out.push(r['通知ID']);
  });
  // 選項題（「管理者問題」）由 lineAdminQuestionTick_ 接著推，按鈕與既有流程相同
  return { pushed: out };
}

/* ---------------- 五分鐘排程 ---------------- */
function lineAdminTick_() {
  if (!lineConfigured_() || linePushMode_() === 'off') { return { skipped: 'off' }; }
  var out = {};
  try { out.rulings = lineAdminRulingTick_(); } catch (e) { out.rulingsError = String(e && e.message || e); }
  try { out.review = lineAdminReviewTick_(); } catch (e2) { out.reviewError = String(e2 && e2.message || e2); }
  try { out.verify = lineAdminVerifyTick_(); } catch (e3) { out.verifyError = String(e3 && e3.message || e3); }
  try { out.notice = lineAdminNoticeTick_(); } catch (e5) { out.noticeError = String(e5 && e5.message || e5); }
  try { out.questions = lineAdminQuestionTick_(); } catch (e4) { out.questionsError = String(e4 && e4.message || e4); }
  return out;
}
/** 今天是不是已經有完成的影片（臨時開播、手動投稿）。 */
function noVideoDone_(today) {
  var v = bestVideoRow_(readSheetFields_('影片清單', ['發布日期', '處理狀態']), today);
  return !!v && /^(?:完成|處理中|逐字稿已就緒|待複核)$/.test(String(v['處理狀態'] || '').trim());
}
/**
 * 2026/12/15 管理者：11:40 還沒抓到影片不等於今天沒有影片。前一集有預告才直接說停播；沒有預告要等取稿流程
 * 約 12:00 核對頻道後寫下「今日無直播」。回傳卡片要寫的依據；還不能下結論回空字串（五分鐘後再看）。
 */
function lineAdminNoVideoBasis_(note, today, hhmm) {
  if (!/沒有影片|今日無影片/.test(note)) { return note || '今天沒有複核。'; }   // 其他未執行原因照原樣送
  if (noVideoDone_(today)) { return '影片在 11:40 之後才抓到，今天沒有做寄信前複核；整理與寄送照常進行。'; }
  var told = lineAdminNoVideoNote_(readSheetObjects_('系統狀態'), today);
  if (told) { return told; }
  return hhmm >= 1530 ? '到 15:30 還沒抓到影片，也還沒能確認今天停播，請到後台「自動化監控」查看取稿狀態。' : '';
}
/** 複核一完成就送 ① ②（同一天只送一次）。 */
function lineAdminReviewTick_() {
  var today = todayStr_(), props = PropertiesService.getScriptProperties();
  var sentDay = props.getProperty('LINE_ADMIN_REVIEW_DAY');
  if (sentDay === today) { return 'sent'; }
  if (typeof whyClosed_ === 'function' && whyClosed_(new Date())) { return 'closed'; }
  var hhmm = Number(Utilities.formatDate(new Date(), 'Asia/Taipei', 'HHmm'));
  if (hhmm < 1130 || hhmm > 1800) { return 'window'; }
  if (!lineAdminPushUids_().length) { return 'no-admin'; }   // 全部暫停：不記今天已送；開啟通知的回覆會帶待裁示
  var data = lineAdminReviewData_(today, false);
  if (!data) {
    // 2026/12/15：雲端複核沒寫紀錄時，停播通知照樣送，依據直接讀取稿流程的紀錄
    var note = hhmm >= 1145 && !noVideoDone_(today) ? lineAdminNoVideoNote_(readSheetObjects_('系統狀態'), today) : '';
    if (!note) { return 'no-review'; }
    data = { day: today, summary: { '狀態': '未執行', '備註': note }, rows: [], screen: [], url: '' };
  }
  var st = String(data.summary['狀態'] || '').trim(), none = st === '未執行';
  if (none && sentDay === today + '|none') { return 'sent:none'; }   // 停播通知一天一則；臨時開播後真正的稽核結果仍會再送
  if (none) {
    var basis = lineAdminNoVideoBasis_(String(data.summary['備註'] || ''), today, hhmm);
    if (!basis) { return 'wait:no-video'; }
    data.summary['備註'] = basis;
  }
  if ((st === '複核中' || st === '修正中') && hhmm < 1300) { return 'wait:' + st; }
  var msgs = [lineAdminReviewFlex_(data)], p = lineAdminPendingFlex_(data);
  if (p) { msgs.push(p); }
  var q = lineQueue_({ id: (none ? 'admin-none|' : 'admin|') + today, kind: 'admin', date: today, source: (none ? '今天沒有影片 ' : '每日複核 ') + today,
    expiresAt: lineParseTaipei_(today + ' 23:59:59'), messages: msgs });
  props.setProperty('LINE_ADMIN_REVIEW_DAY', today + (none ? '|none' : ''));
  if (q.created) { lineDeliverTick_({ only: q.id, budgetMs: 45000 }); }
  return q.created ? 'queued' : 'exists';
}
/** 裁示結果回報到 LINE；待處理太久沒動就再觸發一次雲端。 */
function lineAdminRulingTick_() {
  if (lineProp_('LINE_RULE_OPEN') !== '1') { return 'idle'; }
  var book = lineAdminBook_();
  if (!book) { return 'no-book'; }
  var sh = lineAdminRuleSheet_(book), rows = lineAdminReadTab_(book, LINE_ADMIN_RULE_TAB_, '');
  var plan = lineAdminReportPlan_(rows), ready = plan.final;
  var open = rows.filter(function (r) { return /^(?:待處理|處理中|套用中)$/.test(r['狀態']); });
  var res = { reported: 0, started: 0, open: open.length };
  var col = LINE_ADMIN_RULE_COLS_.indexOf('LINE回報') + 1, stamp = lineNow_();
  // v220：雲端接手（處理中／套用中）先回報一次；結果出來再回報一次。每則裁示最多兩則推播。
  if (plan.started.length) {
    var sids = plan.started.map(function (r) { return r['裁示ID']; });
    var qs = lineQueue_({ id: 'admin-rule-start|' + sids.join(',').slice(0, 110), kind: 'admin', date: todayStr_(), source: '管理者裁示進度 ' + sids.join(','),
      expiresAt: Date.now() + 2 * 3600 * 1000, messages: [lineAdminStartedFlex_(plan.started)] });
    plan.started.forEach(function (r) { sh.getRange(r._row, col).setValue('接手 ' + stamp); });
    if (qs.created) { lineDeliverTick_({ only: qs.id, budgetMs: 30000 }); }
    res.started = plan.started.length;
  }
  if (ready.length) {
    var ids = ready.map(function (r) { return r['裁示ID']; });
    var chats = ready.filter(function (r) { return r['裁示分類'] === '對話'; }), others = ready.filter(function (r) { return r['裁示分類'] !== '對話'; });
    var msgs = lineAdminChatResultMsgs_(chats).concat(others.length ? [lineAdminResultFlex_(others)] : []).slice(0, 5);
    var q = lineQueue_({ id: 'admin-rule|' + ids.join(',').slice(0, 120), kind: 'admin', date: todayStr_(), source: '管理者裁示 ' + ids.join(','),
      expiresAt: Date.now() + 6 * 3600 * 1000, messages: msgs });
    ready.forEach(function (r) { sh.getRange(r._row, col).setValue(stamp); });
    if (q.created) { lineDeliverTick_({ only: q.id, budgetMs: 45000 }); }
    res.reported = ready.length;
  }
  var waiting = open.filter(function (r) { return r['狀態'] === '待處理'; });
  if (waiting.length && Date.now() - Number(lineProp_('LINE_RULE_FIRE_AT') || 0) > LINE_ADMIN_FIRE_GAP_MS_) {
    res.refire = lineAdminFire_(waiting.map(function (r) { return r['裁示ID']; }));
  }
  if (!open.length) { lineSetProp_('LINE_RULE_OPEN', ''); }
  return res;
}
