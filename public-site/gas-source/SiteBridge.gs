/** GitHub Pages 原站前台的傳輸橋接；畫面檔案仍是原本的 Index/Stylesheet/JavaScript。 */
function siteBridgeSetup() {
  var p = PropertiesService.getScriptProperties();
  var token = p.getProperty('SITE_BRIDGE_TOKEN');
  if (!token || token.length < 32) {
    token = Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, '');
    p.setProperty('SITE_BRIDGE_TOKEN', token);
  }
  Logger.log('把這串貼進 Cloudflare Worker 的 SITE_BRIDGE_TOKEN Secret（不要貼進 GitHub）：' + token);
  return { ok: true, configured: true };
}

function siteBridge_(e) {
  var token = PropertiesService.getScriptProperties().getProperty('SITE_BRIDGE_TOKEN');
  if (!token || token.length < 32) { return { ok: false, error: 'bridge-not-configured' }; }
  var body;
  try { body = JSON.parse(String(e && e.postData && e.postData.contents || '')); }
  catch (err) { return { ok: false, error: 'invalid-json' }; }
  if (!body || body.bridgeToken !== token) { return { ok: false, error: 'unauthorized' }; }
  var args = body.args;
  // v90：上限 8（與網站 API Worker 一致）。後台「現有持股」改名稱、代號或回合開始日時要帶 8 個參數，
  // 先前上限 5，Pages 後台按儲存一律失敗（2026/09/30 管理者回報按鈕無法使用）。
  if (!Array.isArray(args) || args.length > 8) { return { ok: false, error: 'invalid-args' }; }

  /* 不用 globalThis[method] 任意呼叫：即使前台遭注入，也絕不能調到後台、
     寄信、排程、讀密鑰或清表函式。只列原站公開 HTML 實際用的 API。 */
  var methods = {
    apiAsk: apiAsk,
    apiFormatTranscript: apiFormatTranscript,
    apiGetCandlesBundle: apiGetCandlesBundle,
    apiGetBattleData: apiGetBattleData,
    apiGetAlertBase: apiGetAlertBase,
    apiGetAlertBoard: apiGetAlertBoard,
    apiGetDashboard: apiGetDashboard,
    apiGetHoldingsTracker: apiGetHoldingsTracker,
    apiGetLineEntry: apiGetLineEntry,
    apiGetMailContent: apiGetMailContent,
    apiGetMemberSms: apiGetMemberSms,
    apiGetPerformanceSeries: apiGetPerformanceSeries,
    apiGetQuotesFor: apiGetQuotesFor,
    apiGetStockFundamentals: apiGetStockFundamentals,
    apiGetStockSummary: apiGetStockSummary,
    apiGetTechStats: apiGetTechStats,
    apiGetTranscript: apiGetTranscript,
    apiGetUserContext: apiGetUserContext,
    apiListMailDates: apiListMailDates,
    apiListModels: apiListModels,
    apiListRecordDates: apiListRecordDates,
    apiListSmsDates: apiListSmsDates,
    apiListTranscriptDates: apiListTranscriptDates,
    apiLogUsage: apiLogUsage,
    apiLookupSubscription: apiLookupSubscription,
    apiResetSession: apiResetSession,
    apiSearchByDate: apiSearchByDate,
    apiSearchStock: apiSearchStock,
    apiSendUnsubscribeLink: apiSendUnsubscribeLink,
    apiStopAllMail: apiStopAllMail,
    apiSubscribe: apiSubscribe,
    apiSubmitFeedback: apiSubmitFeedback,
    apiSuggestCodes: apiSuggestCodes,
    apiUnsubscribeConfirm: apiUnsubscribeConfirm,
    apiUpdateSubscription: apiUpdateSubscription,
    apiValidateKey: apiValidateKey
  };
  var method = String(body.method || '');
  if(method === 'adminSecurityEmail'){
    try{ADMIN_SECURITY_CONTEXT_=adminSecurityGrant_(body);return {ok:true,result:adminSecurityEmail_.apply(null,args)};}
    catch(securityError){return {ok:false,error:'admin-security-denied'};}
    finally{ADMIN_SECURITY_CONTEXT_=null;}
  }
  if (!Object.prototype.hasOwnProperty.call(methods, method)) {
    /* 後台原版面也可從 Pages 開，但絕不能只靠前端隱藏按鈕。
       所有後台請求在這裡再驗一次 ADMIN_KEY；登入交原函式驗證並回原有訊息。 */
    var adminNames = ('apiAdminCancelCrawl apiAdminCancelDaySync apiAdminCancelFix ' +
      'apiAdminCancelFullFix apiAdminCancelJob apiAdminCancelRefresh apiAdminCancelSmsJob ' +
      'apiAdminChainState apiAdminCrawlState apiAdminCrawlTranscript apiAdminDayRows ' +
      'apiAdminReviewHistory apiAdminReviewHistorySave apiAdminDaySyncState apiAdminDecisions apiAdminDeleteRow apiAdminDeleteSms ' +
      'apiAdminDeleteSmsBatch apiAdminDispatch apiAdminFixState apiAdminFullFixState ' +
      'apiAdminHeldList apiAdminHoldToday apiAdminJobStatus ' +
      'apiAdminKCoverage apiAdminLineBindCode apiAdminLineClearTesters ' +
      'apiAdminLineDiagnose apiAdminLineLookup apiAdminLineRetry apiAdminLineSaveConfig ' +
      'apiAdminLineSetupRichMenu apiAdminLineStatus apiAdminLineTestPush ' +
      'apiAdminLineValidate apiAdminListSms apiAdminLogin apiAdminManualDays ' +
      'apiAdminSetSmsEmail apiAdminSubscribers apiAdminSubscriberRemove apiAdminLineConversation apiAdminLineStop apiAdminLinePushLog apiAdminLinePushDetail ' +
      'apiAdminManualEntry apiAdminMergeTranscripts apiAdminOpsDay apiAdminPreviewCleanup ' +
      'apiAdminRebuildMail apiAdminReclassify apiAdminResumeFullFix apiAdminResumeJob ' +
      'apiAdminRetryFullFixStep apiAdminRunInfo apiAdminSetDailyPushDefault apiAdminSetDailyPushStart ' +
      'apiAdminSetHoldingCost apiAdminSetTrackerDays apiAdminSetTrackerExcluded apiAdminSmsDays apiAdminSmsState apiAdminStartDaySync ' +
      'apiAdminStartFullFix apiAdminStartRefreshFrom apiAdminStartSmsJob apiAdminSubmit ' +
      'apiAdminTodayStatus apiAdminUpdateRow').split(' ');
    if (adminNames.indexOf(method) < 0) { return { ok: false, error: 'method-not-allowed' }; }
    var adminKey = PropertiesService.getScriptProperties().getProperty('ADMIN_KEY');
    if(typeof adminSecurityEnabled_==='function'&&adminSecurityEnabled_()){
      try{ADMIN_SECURITY_CONTEXT_=adminSecurityGrant_(body);args=args.slice();args[0]=ADMIN_SECURITY_CONTEXT_;}
      catch(securityError){return {ok:false,error:'admin-security-denied'};}
    } else if (method !== 'apiAdminLogin' && (!adminKey || String(args[0] || '') !== adminKey)) {
      return { ok: false, error: 'admin-unauthorized' };
    }
    if (typeof globalThis[method] !== 'function') { return { ok: false, error: 'method-unavailable' }; }
    methods[method] = globalThis[method];
  }
  var started = Date.now();
  try {
    var result = methods[method].apply(null, args);
    // v88：只記公開讀取的函式名與耗時；不記參數、管理密鑰或回應內容。
    if (/^apiGet(?:Dashboard|StockSummary|QuotesFor)$/.test(method)) {
      try { CACHE.put('api_read_v88_' + method, JSON.stringify({ method: method,
        ms: Date.now() - started, at: Utilities.formatDate(new Date(), TZ, 'yyyy/MM/dd HH:mm:ss') }), 900); } catch (e) {}
    }
    return { ok: true, result: result };
  }
  catch (err) { return { ok: false, error: String(err && err.message || err).slice(0, 200) }; }
  finally { ADMIN_SECURITY_CONTEXT_=null; }
}
