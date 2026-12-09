"""在管理者獨立的Google試算表保存經驗證備份，不退回主表。"""
import argparse,json,re,time,sys
from pathlib import Path
import requests

LOCK_BUSY='備份鎖忙碌'
SOURCE_MOVED='備份核對不符'
# 2026/12/09：備份檔被 Google 以「檔案太大」擋下時，Apps Script 會換新備份檔並在新檔重做；萬一這次回應仍是這個錯誤，重試一次即可
TOO_LARGE=re.compile(r'too large|above the limit of|超過分卷門檻',re.I)
# 一份就數十 MB 的大表只備份要改的那一天（Apps Script 端 BACKUP_ARCHIVE_DAY_TABLES_）
DAY_TABLES=('逐字稿判讀稽核','影片清單')
sleep=time.sleep

def archive_request(pl,op,names=()):
    if not pl.APPS_SCRIPT_URL or not pl.ADMIN_KEY:
        raise RuntimeError('獨立備份需要 APPS_SCRIPT_URL 與 ADMIN_KEY；未寫入正式資料')
    # 重複快照具有冪等性：備份服務依來源工作表識別碼與輸入摘要索引。
    # 2026/11/06：Apps Script 的備份要拿整個專案的鎖（只等 10 秒），五分鐘排程正在跑時就回「備份鎖忙碌」。
    # 以前這個錯誤不在重試範圍，單日章節修正因此中斷；現在鎖忙碌也重試，間隔漸長，合計約 4 分鐘。
    error=''
    waits=(5,10,15,20,30,40,50,60)
    for attempt in range(len(waits)+1):
        try:
            r=requests.get(pl.APPS_SCRIPT_URL,params={'action':'backup-archive','key':pl.ADMIN_KEY,'source':pl.SPREADSHEET_ID,'op':op,'names':json.dumps(list(names),ensure_ascii=False)},timeout=230,headers={'User-Agent':'stock-backup-archive'})
            data=r.json()
            if not data.get('ok'):
                message=str(data.get('error') or '備份未通過核對')
                # 2026/11/10：快照期間來源分頁被五分鐘排程改到（「備份核對不符：會員簡訊」）也是暫時性的，重試即可；原分頁不受影響。
                if LOCK_BUSY not in message and SOURCE_MOVED not in message and not TOO_LARGE.search(message):raise RuntimeError(message)
                error=message
            else:
                return data
        except (requests.RequestException,ValueError) as exc:
            error=type(exc).__name__
        if attempt<len(waits):
            print(f'獨立備份第 {attempt+1} 次未完成（{error}），{waits[attempt]} 秒後重試',flush=True)
            sleep(waits[attempt])
    raise RuntimeError('備份回應未能確認；正式寫入已停止：'+error)

def snapshot_request(names,day=None):
    """純函式：分頁名稱 → 送給 Apps Script 的清單；大表一定要帶日期（只備份那一天的列）。"""
    out=[]
    for n in names:
        if n in DAY_TABLES:
            if not day:raise RuntimeError(f'「{n}」只備份要改的那一天，請帶日期；未寫入正式資料')
            out.append({'name':n,'day':day})
        else:out.append(n)
    return out

def backup_tables(pl,book,names,day=None):
    names=tuple(names)
    request=snapshot_request(names,day)
    try:
        result=archive_request(pl,'snapshot',request)
    except RuntimeError as exc:
        # /exec 還沒切到 2026/12/09 的版本時，舊版不認得「只備份當天」的寫法：退回整張備份（舊行為），不讓套用卡住
        if '不在允許範圍' not in str(exc) or request==list(names):raise
        print('正式 Apps Script 還是舊版，這次整張備份')
        result=archive_request(pl,'snapshot',list(names))
    if result.get('sourceId')!=book.id or len(result.get('verified') or [])!=len(names):
        raise RuntimeError('備份來源或分頁數不符；未寫入正式資料')
    reused=[v.get('name') for v in result['verified'] if v.get('reused')]
    print('獨立備份已核對：'+str(len(names))+' 張工作表'+(f'（{"、".join(reused)} 今天已有第一份，沿用）' if reused else ''))
    for r in result.get('rotations') or []:
        print(f"備份檔已自動換新：{r.get('reason')}；新檔已自動接上 Apps Script（BACKUP_SPREADSHEET_ID），GitHub 不用改；舊檔保留不刪")
    return result

def maintain(pl):
    """2026/12/09：每天的容量檢查。接近 950 萬格或 60MB 就新增備份檔接手；沒到不動。不清理任何備份（11/12 管理者：雲端硬碟資料不刪）。"""
    try:
        result=archive_request(pl,'maintain')
    except RuntimeError as exc:
        if '不支援' not in str(exc):raise
        print('正式 Apps Script 還沒有容量檢查（等 /exec 切到 2026/12/09 之後的版本）；這次略過')
        return None
    r=result.get('rotate') or {}
    mb=(result.get('bytes') or 0)/1e6
    print(f"獨立備份檔：{result.get('archived')} 份、{result.get('cells',0):,} 格、約 {mb:.1f}MB（換新門檻 {result.get('rotateCells',0):,} 格／{(result.get('rotateBytes') or 0)/1e6:.0f}MB）")
    if r.get('rotated'):
        print(f"已新增備份檔接手：{r.get('reason')}；Apps Script 已自動改 BACKUP_SPREADSHEET_ID，GitHub 不用改；舊檔保留不刪；已寄信通知管理者")
    else:
        print('還沒到門檻，維持目前的備份檔')
    return result

def prune(pl,dry):
    """2026/11/18 管理者同意清掉超過 7 天的獨立備份（備份檔超過試算表 1,000 萬格上限，所有修正寫入都停在備份）。
    規則在 Apps Script（backupArchivePrune_）：只清核對時間早於 7 天的備份分頁，每個來源分頁永遠留最新一份，目錄列不刪、
    狀態改成「已清理 日期」。--prune-preview 只列出；--prune 分批清到沒有可清的為止。不動主表、不寄送。"""
    for _ in range(30):
        result=archive_request(pl,'prune-preview' if dry else 'prune')
        print(json.dumps({k:result.get(k) for k in ('cells','cellLimit','archived','prunable','prunableCells','oldest','pruned','left')},ensure_ascii=False))
        for d in (result.get('plan') or [])[:60]:print('  ',d.get('at'),d.get('name'))
        if dry or not result.get('left'):return result
    raise RuntimeError('本輪已到批次上限；可安全接續清理')

def main():
    p=argparse.ArgumentParser();p.add_argument('--migrate',action='store_true')
    p.add_argument('--prune-preview',action='store_true');p.add_argument('--prune',action='store_true')
    p.add_argument('--rotate',action='store_true',help='2026/11/18：換新備份檔（舊檔已被 Google 設為唯讀；舊檔保留不刪）')
    p.add_argument('--maintain',action='store_true',help='2026/12/09：每日容量檢查，接近上限自動新增備份檔');a=p.parse_args()
    if a.maintain:
        # 容量檢查只需要 Apps Script 網址與管理金鑰，不載入整個 pipeline（排程環境只裝 requests）
        import os,types
        maintain(types.SimpleNamespace(**{k:os.environ.get(k,'') for k in ('APPS_SCRIPT_URL','ADMIN_KEY','SPREADSHEET_ID')}));return
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pipeline'));import pipeline as pl
    if a.rotate:
        result=archive_request(pl,'rotate')
        print(json.dumps({k:result.get(k) for k in ('configured','archived','cells','cellLimit','rotate')},ensure_ascii=False))
        if not (result.get('rotate') or {}).get('rotated'):raise RuntimeError('沒有換新備份檔')
        return
    if a.prune_preview or a.prune:
        prune(pl,dry=a.prune_preview);return
    op='migrate' if a.migrate else 'status'
    for _ in range(40):
        result=archive_request(pl,op)
        print(json.dumps(result,ensure_ascii=False))
        if not a.migrate or result.get('done'):return
        if result.get('errors') or not result.get('verified'):raise RuntimeError('搬移尚未完成；原分頁保留，須核對上述原因')
    raise RuntimeError('本輪已到批次上限；可安全接續搬移，原分頁未提前移除')
if __name__=='__main__':main()
