/*
 * 畫面標題列實看工具（瀏覽器，不花模型請求）
 * 2026/12/07 用來建 12/07 0:44–0:59 的真實時間軸；交接給其他 AI 建更多天的標準答案。
 *
 * 用法：
 *   1. 在瀏覽器開 https://www.youtube.com/watch?v=<影片ID>，播放器畫質設 1080p，先按一次播放再暫停。
 *   2. 開 DevTools Console 貼上本檔全部內容。
 *   3. 掃描換股點（背景跑，不會卡住 Console）：
 *        probe.scan(44*60, 59*60, 3)          // 起、迄（秒）、每幾秒取一張
 *      進度看 probe.state.done / probe.state.total；完成後 probe.state.changes 是換股點清單。
 *   4. 把換股點的標題列疊成一張圖蓋在頁面上，截圖核對：
 *        probe.stack(probe.state.changes.map(c => c.t))      // 或自己給秒數陣列
 *        probe.clear()                                         // 移除疊圖
 *      stack 逐格跳時間，十幾格要 20–60 秒；用自動化工具（單次執行有逾時）時不要 await，
 *      呼叫後輪詢 document.getElementById('probe-overlay') 出現再截圖。
 *      跳到還沒緩衝的位置偶爾會拿到黑格：先 player.playVideo() 幾秒讓它緩衝，或重跑一次 stack。
 *
 * 版面（2026/12/07 實看）：XQ 畫面左上角標題列。
 *   K 線圖：「名稱(代號) 日線圖 日期」，報價視窗：「名稱(代號) 時間 價格 漲跌」。先名稱、代號在括號裡。
 *   1080p 原生座標約 x 0–1100、y 90–165（K 線圖）；報價視窗有時在 y 0–75。兩區都裁，CROPS 可自行調整。
 *
 * 教訓：比對換股要用名稱區夠高的解析度。第一次縮成 76×8 比對，漏掉「台達電→聯發科」(0:46:02)
 * 與「南電→祥碩」(0:56:48)，因為同一版面只差名稱幾個字。這裡用 360×24 灰階、平均差 > 門檻才算換。
 */
(() => {
  const CROPS = [
    { name: 'chart', x: 0, y: 90, w: 1100, h: 75 },
    { name: 'quote', x: 130, y: 0, w: 760, h: 75 },
  ];
  const SIG_W = 360, SIG_H = 24, THRESHOLD = 6;
  const video = document.querySelector('video');
  const player = document.getElementById('movie_player');
  if (!video || !player) throw new Error('找不到 YouTube 播放器');
  player.mute && player.mute();
  player.pauseVideo && player.pauseVideo();

  const hms = s => { s = Math.round(s); return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };
  const sleep = ms => new Promise(r => setTimeout(r, ms));

  async function seek(t) {
    await new Promise(resolve => {
      const done = () => { video.removeEventListener('seeked', done); resolve(); };
      video.addEventListener('seeked', done);
      player.seekTo(t, true);
      setTimeout(done, 4000);
    });
    // 沒緩衝到的位置 seeked 後畫面還是黑的：等到 readyState ≥ 2（有目前這一格）再多等兩個 frame
    for (let i = 0; i < 40 && video.readyState < 2; i++) await sleep(100);
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    await sleep(150);
  }

  function grab(crop, outW = crop.w, outH = crop.h) {
    const sx = video.videoWidth / 1920, sy = video.videoHeight / 1080;   // 畫質不是 1080p 時按比例換算
    const c = document.createElement('canvas');
    c.width = outW; c.height = outH;
    c.getContext('2d').drawImage(video, crop.x * sx, crop.y * sy, crop.w * sx, crop.h * sy, 0, 0, outW, outH);
    return c;
  }

  function signature() {
    return CROPS.map(crop => {
      const d = grab(crop, SIG_W, SIG_H).getContext('2d').getImageData(0, 0, SIG_W, SIG_H).data;
      const g = new Float32Array(SIG_W * SIG_H);
      for (let i = 0; i < g.length; i++) g[i] = 0.299 * d[i * 4] + 0.587 * d[i * 4 + 1] + 0.114 * d[i * 4 + 2];
      return g;
    });
  }

  const diff = (a, b) => {
    let worst = 0;
    for (let k = 0; k < a.length; k++) {
      let s = 0;
      for (let i = 0; i < a[k].length; i++) s += Math.abs(a[k][i] - b[k][i]);
      worst = Math.max(worst, s / a[k].length);
    }
    return worst;
  };

  const state = { done: 0, total: 0, changes: [], running: false };

  async function scan(start, end, step = 3) {
    if (state.running) return 'already running';
    Object.assign(state, { done: 0, total: Math.floor((end - start) / step) + 1, changes: [], running: true });
    (async () => {
      let prev = null;
      for (let t = start; t <= end; t += step) {
        await seek(t);
        const sig = signature();
        const d = prev ? diff(prev, sig) : Infinity;
        if (d > THRESHOLD) state.changes.push({ t, time: hms(t), diff: Math.round(d * 10) / 10 });
        prev = sig;
        state.done++;
      }
      state.running = false;
    })();
    return `scanning ${state.total} frames in background`;
  }

  async function stack(times, crop = CROPS[0]) {
    clear();
    const rowH = crop.h, labelW = 110;
    const out = document.createElement('canvas');
    out.width = crop.w + labelW; out.height = rowH * times.length;
    const ctx = out.getContext('2d');
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, out.width, out.height);
    for (let i = 0; i < times.length; i++) {
      await seek(times[i]);
      ctx.drawImage(grab(crop), labelW, i * rowH);
      ctx.fillStyle = '#000'; ctx.font = 'bold 22px monospace';
      ctx.fillText(hms(times[i]), 6, i * rowH + rowH / 2 + 8);
      ctx.strokeStyle = '#f00'; ctx.beginPath(); ctx.moveTo(0, (i + 1) * rowH); ctx.lineTo(out.width, (i + 1) * rowH); ctx.stroke();
    }
    out.id = 'probe-overlay';
    Object.assign(out.style, { position: 'fixed', left: '0', top: '0', zIndex: 99999, maxWidth: '100vw', background: '#fff' });
    document.body.appendChild(out);
    return `${times.length} rows stacked; screenshot now, then probe.clear()`;
  }

  function clear() { document.getElementById('probe-overlay')?.remove(); }

  window.probe = { scan, stack, clear, state, CROPS, hms };
  return 'probe ready: probe.scan(start, end, step) / probe.stack([sec...]) / probe.clear()';
})();
