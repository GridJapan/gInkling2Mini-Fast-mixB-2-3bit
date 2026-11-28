'use strict';
// Inkling 2 Mini Fast mixB 管理ウィンドウ（Windows）。GridJapan の「ローカルLLM管理ウィンドウ for Windows」の Electron 部分を元にしたもの。

const { app, BrowserWindow, dialog, ipcMain } = require('electron');
const http = require('node:http');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');
const { spawn } = require('node:child_process');

// APP_NAME はデータの保存場所（%APPDATA%\Inkling-mixB-Manager）と、二重起動を防ぐ鍵にも使う
const APP_NAME = 'Inkling-mixB-Manager';
const DISPLAY_NAME = 'Inkling 2 Mini Fast mixB 管理ウィンドウ';
const APP_VERSION_LABEL = 'ver1.0';
const WINDOW_TITLE = `${DISPLAY_NAME} ${APP_VERSION_LABEL}`;
process.title = APP_NAME;
app.setName(APP_NAME);
// ウィンドウの設定（位置・大きさ・常に前面）は %APPDATA%\Inkling-mixB-Manager\window-settings.json
app.setPath('userData', path.join(app.getPath('appData'), APP_NAME));
app.setAppUserModelId('jp.gridjapan.inkling-mixb-manager');
// .bat を 2 回押すと重なって起動することがある。ウィンドウの持ち主を 1 つにし、2 つ目は前面に出すだけにする
const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) app.exit(0);

let mainWindow = null;
let closeFlowActive = false;
let shutdownRetryCount = 0;
let releaseConfirmed = false;
let allowWindowClose = false;
let allowAppQuit = false;
let managerUrl = null;
let alwaysOnTop = true;
let windowSize = { width: 533, height: 640 };   // モデルは 1 つなので、元の版（777）より低くした
// ウィンドウの位置も覚える（アプリ再起動・次の起動で同じ場所に出す。2026-11-12）
let windowPosition = null;
let saveWindowSizeTimer = null;
let managerRecoveryActive = false;
let recoveryNavigationActive = false;
let managerHealthLostAt = null;
let managerHealthCheckActive = false;
let managerRecoveryFailures = 0;
let managerRecoveryRetryAt = 0;
let initialLoadRecoveryStarted = false;
let launchConfig = {};
try {
  launchConfig = JSON.parse(fs.readFileSync(path.join(__dirname, 'manager-launch.json'), 'utf8'));
} catch (_) {}
const RUN_DIR = process.env.LOCAL_LLM_MANAGER_RUN_DIR || launchConfig.runDir || '';
const ELECTRON_PID_FILE = RUN_DIR ? path.join(RUN_DIR, 'electron.pid') : null;
const INTERNAL_DIR = process.env.LOCAL_LLM_MANAGER_INTERNAL_DIR || launchConfig.internalDir
  ? path.resolve(process.env.LOCAL_LLM_MANAGER_INTERNAL_DIR || launchConfig.internalDir) : null;

function logManagerApp(message) {
  try {
    const log = path.join(INTERNAL_DIR, 'logs', 'manager-electron.log');
    fs.mkdirSync(path.dirname(log), { recursive: true });
    fs.appendFileSync(log, `[${new Date().toISOString()}] ${message}\n`, { mode: 0o600 });
  } catch (_) {}
}

app.on('second-instance', (_event, commandLine) => {
  const candidate = commandLine.find(value => /^https?:\/\//i.test(value));
  if (candidate && !recoveryNavigationActive) {
    try {
      const nextUrl = new URL(candidate);
      checkLocalManagerUrl(nextUrl);
      void getJson(new URL('/api/health', nextUrl), 1200).then(() => {
        if (managerRecoveryActive || !mainWindow || mainWindow.isDestroyed()) return;
        if (managerUrl && nextUrl.href !== managerUrl.href) {
          managerUrl = nextUrl;
          mainWindow.loadURL(managerUrl.toString()).catch(error => console.error(`${APP_NAME}: URL更新失敗: ${error.message}`));
        }
      }).catch(() => {});
    } catch (error) {
      console.error(`${APP_NAME}: second launch URL ignored: ${error.message}`);
    }
  }
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  }
});

function windowSettingsPath() {
  return path.join(app.getPath('userData'), 'window-settings.json');
}

function loadWindowSettings() {
  try {
    const saved = JSON.parse(require('node:fs').readFileSync(windowSettingsPath(), 'utf8'));
    if (typeof saved.alwaysOnTop === 'boolean') alwaysOnTop = saved.alwaysOnTop;
    if (Number.isFinite(saved.width) && Number.isFinite(saved.height)) {
      windowSize = { width: Math.max(390, Math.round(saved.width)), height: Math.max(560, Math.round(saved.height)) };
    }
    if (Number.isFinite(saved.x) && Number.isFinite(saved.y)) windowPosition = { x: Math.round(saved.x), y: Math.round(saved.y) };
  } catch (_) {}
}

function saveWindowSettings() {
  const fs = require('node:fs');
  const file = windowSettingsPath();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  if (mainWindow && !mainWindow.isDestroyed()) {
    const bounds = mainWindow.getBounds();
    windowSize = { width: bounds.width, height: bounds.height };
    windowPosition = { x: bounds.x, y: bounds.y };
  }
  fs.writeFileSync(file, JSON.stringify({ alwaysOnTop, ...windowSize, ...(windowPosition || {}) }, null, 2) + '\n', { mode: 0o600 });
}

// 覚えた位置が、今つながっている画面の中に見えるときだけ使う（外部ディスプレイを外したときに画面の外へ出さない）
function visibleWindowPosition() {
  if (!windowPosition) return null;
  try {
    const { screen } = require('electron');
    const { x, y } = windowPosition, { width } = windowSize;
    const titleBar = { x: x + 40, y, width: Math.max(80, width - 80), height: 30 };
    const visible = screen.getAllDisplays().some(({ workArea: a }) =>
      titleBar.x < a.x + a.width && titleBar.x + titleBar.width > a.x && titleBar.y >= a.y && titleBar.y < a.y + a.height - 30);
    return visible ? windowPosition : null;
  } catch (_) {
    return null;
  }
}

function scheduleWindowSizeSave() {
  if (saveWindowSizeTimer) clearTimeout(saveWindowSizeTimer);
  saveWindowSizeTimer = setTimeout(() => { saveWindowSizeTimer = null; saveWindowSettings(); }, 500);
}

function clearPreviousShutdownMarker() {
  if (!RUN_DIR) return;
  const marker = path.join(RUN_DIR, 'manager-shutdown-requested');
  try {
    if (!fs.existsSync(marker)) return;
    fs.rmSync(marker, { force: true });
    logManagerApp('新しいアプリ起動を検知し、前回の停止マーカーを解除しました');
  } catch (error) {
    logManagerApp(`前回の停止マーカーを解除できません: ${error.message}`);
  }
}

ipcMain.handle('local-llm-window:get-always-on-top', () => alwaysOnTop);
ipcMain.handle('local-llm-window:set-always-on-top', (_event, enabled) => {
  if (typeof enabled !== 'boolean') throw new TypeError('alwaysOnTopはbooleanで指定してください');
  alwaysOnTop = enabled;
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.setAlwaysOnTop(enabled);
  saveWindowSettings();
  return { enabled: alwaysOnTop };
});

function delay(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

function processCommand(pid) {
  try {
    // Windows には ps が無い。Win32_Process の CommandLine を読む（窓は出さない）
    return require('node:child_process').execFileSync('powershell.exe', [
      '-NoProfile', '-NonInteractive', '-Command',
      `(Get-CimInstance Win32_Process -Filter 'ProcessId=${Number(pid)}').CommandLine`,
    ], { encoding: 'utf8', timeout: 8000, windowsHide: true }).trim();
  } catch (_) { return ''; }
}

function isOwnedManager(pid) {
  if (!Number.isSafeInteger(pid) || pid <= 4) return false;
  const command = processCommand(pid).toLowerCase();
  return command.includes(path.join(INTERNAL_DIR, 'manager-ui', 'manager.py').toLowerCase());
}

// 起動スクリプト（start-manager-window.ps1）が見つけた Python を使う（無ければ PATH の python）
function findPython() {
  try {
    const saved = fs.readFileSync(path.join(INTERNAL_DIR, 'run', 'python-path.txt'), 'utf8').trim();
    if (saved && fs.existsSync(saved)) return saved;
  } catch (_) {}
  return 'python';
}

async function recoverManagerServer() {
  if (!INTERNAL_DIR || !mainWindow || mainWindow.isDestroyed()) throw new Error('管理サーバーの作業場所を特定できません');
  if (managerRecoveryActive) throw new Error('管理サーバーを再起動しています');
  managerRecoveryActive = true;
  try {
    const runDir = path.join(INTERNAL_DIR, 'run');
    const pidFile = path.join(runDir, 'manager.pid');
    const portFile = path.join(runDir, 'manager-port');
    const managerScript = path.join(INTERNAL_DIR, 'manager-ui', 'manager.py');
    const launchLog = path.join(INTERNAL_DIR, 'logs', 'manager-launch.log');
    if (!fs.existsSync(managerScript)) throw new Error('管理サーバーのファイルが見つかりません');
    fs.mkdirSync(runDir, { recursive: true });
    fs.mkdirSync(path.dirname(launchLog), { recursive: true });

    let pid = 0;
    try { pid = Number(fs.readFileSync(pidFile, 'utf8').trim()); } catch (_) {}
    if (isOwnedManager(pid)) {
      // Windows の process.kill はすぐ終わらせる（TerminateProcess）。llama-server は残り、新しい管理サーバーが引き継ぐ
      try { process.kill(pid); } catch (_) {}
      for (let i = 0; i < 50 && isOwnedManager(pid); i++) await delay(100);
    }

    fs.rmSync(pidFile, { force: true });
    fs.rmSync(portFile, { force: true });
    fs.rmSync(path.join(runDir, 'manager-shutdown-requested'), { force: true });
    const logFd = fs.openSync(launchLog, 'a', 0o600);
    const env = { ...process.env };
    delete env.ELECTRON_RUN_AS_NODE;
    const child = spawn(findPython(), [managerScript], {
      cwd: INTERNAL_DIR, detached: true, windowsHide: true, stdio: ['ignore', logFd, logFd], env,
    });
    fs.closeSync(logFd);
    child.unref();

    let nextPort = 0;
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline) {
      try {
        const candidate = Number(fs.readFileSync(portFile, 'utf8').trim());
        if (Number.isInteger(candidate) && candidate > 0) {
          const url = new URL(`http://127.0.0.1:${candidate}/`);
          await getJson(new URL('/api/health', url), 1000);
          nextPort = candidate;
          managerUrl = url;
          break;
        }
      } catch (_) {}
      await delay(250);
    }
    if (!nextPort) throw new Error('管理サーバーが60秒以内に応答しませんでした');
    logManagerApp(`管理サーバー再起動完了: ${managerUrl}`);
    recoveryNavigationActive = true;
    let loaded = false;
    for (let attempt = 0; attempt < 4 && !loaded; attempt++) {
      try {
        if (attempt > 0 && !mainWindow.isDestroyed()) mainWindow.webContents.stop();
        await mainWindow.loadURL(managerUrl.toString());
      } catch (error) {
        logManagerApp(`管理画面遷移 ${attempt + 1} 回目: ${error.message}`);
        if (!String(error?.message || error).includes('ERR_ABORTED')) throw error;
      }
      await delay(250);
      loaded = mainWindow.webContents.getURL() === managerUrl.toString();
      logManagerApp(`管理画面遷移後URL: ${mainWindow.webContents.getURL()} (期待値 ${managerUrl}; 成否 ${loaded})`);
    }
    recoveryNavigationActive = false;
    if (!loaded) throw new Error('管理画面を新しい管理サーバーへ切り替えられませんでした');
    mainWindow.show();
    mainWindow.focus();
    return { ok: true, url: managerUrl.toString(), message: '管理サーバーに再接続しました。モデルを準備しています。' };
  } finally {
    recoveryNavigationActive = false;
    managerRecoveryActive = false;
  }
}

ipcMain.handle('local-llm-window:recover-manager', () => recoverManagerServer());
ipcMain.handle('local-llm-window:restart-app', (event) => {
  if (!mainWindow || event.sender !== mainWindow.webContents) {
    throw new Error('管理ウィンドウからの再起動要求ではありません');
  }
  if (!INTERNAL_DIR) throw new Error('管理作業場の場所を確認できません');
  const restartScript = path.join(INTERNAL_DIR, 'restart-manager-window.ps1');
  if (!fs.existsSync(restartScript)) throw new Error('アプリ再起動のスクリプトが見つかりません');
  const logPath = path.join(INTERNAL_DIR, 'logs', 'manager-restart.log');
  fs.mkdirSync(path.dirname(logPath), { recursive: true, mode: 0o700 });
  const logFd = fs.openSync(logPath, 'a', 0o600);
  try {
    const env = { ...process.env };
    delete env.ELECTRON_RUN_AS_NODE;   // 残すと、再起動した Electron が Node として動いて窓が出ない
    // PowerShell 5.1 は、コンソールの無い起動（detached）だと何も実行せずに終わる（2026-11-27 に確かめた）。
    // detached でないと Electron と一緒に止められる（Node の子はジョブに入る）。.bat と同じく start と conhost --headless で
    // コンソール（見えない）を持たせて、Electron から切り離して起動する。出力はスクリプトが logs\manager-restart.log に書く
    const child = spawn('cmd.exe', ['/d', '/c', 'start', '""', 'conhost.exe', '--headless',
      'powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', restartScript], {
      cwd: INTERNAL_DIR,
      detached: true,
      windowsHide: true,
      stdio: ['ignore', logFd, logFd],
      env,
    });
    child.once('error', error => logManagerApp(`アプリ再起動コマンドの起動に失敗: ${error.message}`));
    child.unref();
  } finally {
    fs.closeSync(logFd);
  }
  logManagerApp('画面からアプリ再起動を要求しました');
  return { ok: true, message: '管理ウィンドウと管理サーバーを再起動します' };
});

function requestedManagerUrl() {
  const candidate = process.env.LOCAL_LLM_MANAGER_URL || launchConfig.url || process.argv.find(value => /^https?:\/\//i.test(value));
  if (candidate) return new URL(candidate);
  throw new Error('管理サーバーURLが起動引数にありません。起動用の .bat ファイルから開いてください。');
}

function checkLocalManagerUrl(url) {
  if (!['127.0.0.1', 'localhost'].includes(url.hostname)) {
    throw new Error('管理ウィンドウはこのPCのlocalhostだけに接続できます。');
  }
}

function portIsOpen(port) {
  return new Promise(resolve => {
    const socket = net.createConnection({ host: '127.0.0.1', port });
    const finish = value => {
      socket.destroy();
      resolve(value);
    };
    socket.setTimeout(700);
    socket.once('connect', () => finish(true));
    socket.once('error', () => finish(false));
    socket.once('timeout', () => finish(false));
  });
}

function getJson(url, timeoutMs = 1500) {
  return new Promise((resolve, reject) => {
    const request = http.get(url, { agent: false }, response => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', chunk => { body += chunk; });
      response.on('end', () => {
        if (response.statusCode < 200 || response.statusCode >= 300) {
          reject(new Error(`管理サーバーがHTTP ${response.statusCode}を返しました`));
          return;
        }
        try { resolve(JSON.parse(body)); }
        catch (error) { reject(error); }
      });
    });
    request.setTimeout(timeoutMs, () => request.destroy(new Error('管理サーバーの応答がタイムアウトしました')));
    request.on('error', reject);
  });
}

// 待機中のモデルの API の口と llama-server のポート（管理サーバーが run\listen-ports.json に書く）。
// Windows 版は 1 つの管理サーバーが全モデルの口を持つので、終了のときは全部が閉じるのを待つ
function configuredManagerPorts() {
  const fallback = { ports: [8230, 8231] };
  if (!INTERNAL_DIR) return fallback;
  try {
    const config = JSON.parse(fs.readFileSync(path.join(INTERNAL_DIR, 'run', 'listen-ports.json'), 'utf8'));
    const ports = (config.ports || []).map(Number).filter(x => Number.isInteger(x) && x >= 1024 && x <= 65535);
    return { ports };
  } catch (_) {}
  return fallback;
}

function statusPorts(status) {
  const ports = new Set();
  for (const row of status?.standbyModels || []) {
    if (row.proxy || row.loaded || row.enabled) { ports.add(Number(row.proxyPort)); ports.add(Number(row.serverPort)); }
  }
  for (const x of status?.ports || []) ports.add(Number(x));
  for (const x of [status?.runningProxyPort, status?.runningServerPort]) if (x) ports.add(Number(x));
  return [...ports].filter(x => Number.isInteger(x) && x >= 1024 && x <= 65535);
}

async function anyPortOpen(ports) {
  const open = await Promise.all(ports.map(portIsOpen));
  return open.some(Boolean);
}

function postManagerClose() {
  return new Promise((resolve, reject) => {
    const target = new URL('/api/close', managerUrl);
    const tokenPath = path.join(INTERNAL_DIR, 'run', 'manager-ui-token');
    let token = '';
    try { token = fs.readFileSync(tokenPath, 'utf8').trim(); } catch (_) {}
    const body = '{}';
    const request = http.request(target, {
      method: 'POST',
      agent: false,
      headers: {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(body),
        ...(token ? { 'X-Manager-Token': token } : {}),
      },
    }, response => {
      let raw = '';
      response.setEncoding('utf8');
      response.on('data', chunk => { raw += chunk; });
      response.on('end', () => {
        if (response.statusCode < 200 || response.statusCode >= 300) {
          reject(new Error(`停止APIがHTTP ${response.statusCode}を返しました`));
          return;
        }
        try { resolve(JSON.parse(raw)); } catch (error) { reject(error); }
      });
    });
    request.setTimeout(3000, () => request.destroy(new Error('停止APIが応答しません')));
    request.on('error', reject);
    request.end(body);
  });
}

// 「アプリが生きている」合図を、画面（renderer）ではなく本体（main）から送る（2026-11-24）。
// 画面の合図（renderer.js の setInterval）は、確認ダイアログ（window.confirm）が開いている間や、画面が固まっている間は止まる。
// 管理サーバーは合図が 45 秒途切れると待機中の全モデルとプロキシを止めるので、ダイアログを 45 秒開いたままにしただけで全部が止まっていた
// （2026-11-24 12:17 に M2 で実際に全停止した。docs/manager-window/ に記録）。本体の合図は、アプリが終了・異常終了したときだけ止まる。
let lastMainHeartbeatTick = Date.now();
function postManagerHeartbeat() {
  if (allowAppQuit || !managerUrl || !INTERNAL_DIR) return;
  let token = '';
  try { token = fs.readFileSync(path.join(INTERNAL_DIR, 'run', 'manager-ui-token'), 'utf8').trim(); } catch (_) {}
  const now = Date.now(), gap = (now - lastMainHeartbeatTick) / 1000;
  lastMainHeartbeatTick = now;
  const payload = { client: 'electron', source: 'electron-main' };
  if (gap >= 7) {   // 本体のタイマーが 5 秒以上遅れた（高負荷・スリープ）。止まっていた秒数を両方のログに残す
    payload.stalledSeconds = Math.round(gap - 2);
    logManagerApp(`本体（main）のタイマーが約 ${payload.stalledSeconds} 秒止まっていました`);
  }
  const body = JSON.stringify(payload);
  const request = http.request(new URL('/api/heartbeat', managerUrl), {
    method: 'POST',
    agent: false,
    headers: {
      'Content-Type': 'application/json',
      'Content-Length': Buffer.byteLength(body),
      ...(token ? { 'X-Manager-Token': token } : {}),
    },
  }, response => { response.resume(); });
  request.setTimeout(1500, () => request.destroy());
  request.on('error', () => {});
  request.end(body);
}

async function waitUntilModelReleased(initialStatus) {
  // 待機中のモデルすべての、API の口と llama-server のポートが閉じるのを待つ
  const ports = statusPorts(initialStatus);
  let consecutiveClosed = 0;
  const deadline = Date.now() + 180_000;

  while (Date.now() < deadline) {
    if (!(await anyPortOpen(ports))) {
      consecutiveClosed += 1;
      if (consecutiveClosed >= 3) return true;
    } else {
      consecutiveClosed = 0;
    }
    await delay(500);
  }
  return false;
}

async function monitorManagerAndModel() {
  if (managerHealthCheckActive || managerRecoveryActive || closeFlowActive || allowAppQuit || !managerUrl || !mainWindow || mainWindow.isDestroyed()) return;
  managerHealthCheckActive = true;
  try {
    await getJson(new URL('/api/health', managerUrl), 1200);
    managerHealthLostAt = null;
    managerRecoveryFailures = 0;
    managerRecoveryRetryAt = 0;
  } catch (_) {
    if (managerHealthLostAt === null) managerHealthLostAt = Date.now();
    if (Date.now() - managerHealthLostAt < 10_000) return;
    // A deliberate stop is marked by the manager only after model release.
    // Unexpected API loss should recover the local manager and keep the window open.
    const shutdownMarker = RUN_DIR ? path.join(RUN_DIR, 'manager-shutdown-requested') : '';
    if (shutdownMarker && fs.existsSync(shutdownMarker)) {
      const { ports } = configuredManagerPorts();
      if (await anyPortOpen(ports)) return;
      logManagerApp(`明示的な停止要求を確認し、管理ウィンドウを終了します (${ports.join(', ')})`);
      try {
        await Promise.race([
          mainWindow.webContents.executeJavaScript('window.managerPrepareForProcessExit?.()'),
          delay(1500),
        ]);
      } catch (_) {}
      allowWindowClose = true;
      allowAppQuit = true;
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.close();
      app.quit();
      return;
    }
    if (Date.now() < managerRecoveryRetryAt) return;

    logManagerApp('管理サーバーのヘルス確認が10秒以上失敗しました。Electronを終了せず管理サーバーを復旧します');
    try {
      await recoverManagerServer();
      managerHealthLostAt = null;
      managerRecoveryFailures = 0;
      managerRecoveryRetryAt = 0;
    } catch (error) {
      managerRecoveryFailures += 1;
      const backoffMs = Math.min(60_000, 2_000 * (2 ** Math.min(managerRecoveryFailures - 1, 5)));
      managerRecoveryRetryAt = Date.now() + backoffMs;
      logManagerApp(`管理サーバー復旧 ${managerRecoveryFailures} 回目に失敗。${Math.round(backoffMs / 1000)}秒後に再試行します: ${error.message}`);
      if (mainWindow && !mainWindow.isDestroyed()) {
        try {
          await mainWindow.webContents.executeJavaScript(`window.managerShowRecoveryError?.(${JSON.stringify(error.message)})`);
        } catch (_) {}
      }
    }
  } finally {
    managerHealthCheckActive = false;
  }
}

async function confirmReleaseAndQuit() {
  if (closeFlowActive || !mainWindow || mainWindow.isDestroyed()) return;
  closeFlowActive = true;

  if (!releaseConfirmed) {
    const choice = await dialog.showMessageBox(mainWindow, {
      type: 'warning',
      title: DISPLAY_NAME,
      message: 'メモリを解放して終了します。',
      detail: '待機中のモデル（llama-server）とAPIプロキシを停止し、VRAMとメモリを解放します。OpenCodeや他のAPIクライアントからの接続も切れます。',
      buttons: ['キャンセル', 'メモリを解放して終了'],
      defaultId: 0,
      cancelId: 0,
      noLink: true,
    });

    if (choice.response !== 1) {
      closeFlowActive = false;
      return;
    }
    releaseConfirmed = true;
  }

  try {
    try {
      await Promise.race([
        mainWindow.webContents.executeJavaScript('window.managerBeginShutdown()'),
        delay(2000).then(() => { throw new Error('終了画面の準備がタイムアウトしました'); }),
      ]);
    } catch (_) {}
    let initialStatus;
    try {
      initialStatus = await getJson(new URL('/api/status', managerUrl), 3000);
    } catch (error) {
      initialStatus = configuredManagerPorts();
      logManagerApp(`停止前status APIを読めないため、manager-settings.jsonのポートを監視します: ${error.message}`);
    }
    let releaseError = null;
    try {
      const result = await Promise.race([
        mainWindow.webContents.executeJavaScript('window.managerCloseAndRelease()'),
        delay(10_000).then(() => { throw new Error('画面からの停止要求がタイムアウトしました'); }),
      ]);
      if (!result || result.ok !== true) releaseError = new Error(result?.message || '停止APIが終了要求を受け付けませんでした。');
    } catch (error) {
      // 終了要求の応答前に管理APIが終了しても、モデルとプロキシのポートが
      // 閉じたことを確認できれば終了してよい。接続エラーだけで終了を中断しない。
      releaseError = error;
    }
    if (releaseError) {
      try {
        const result = await postManagerClose();
        if (result?.ok === true) {
          releaseError = null;
          logManagerApp('画面応答または停止応答が不完全なため、Electron本体から停止要求を送信しました');
        }
      } catch (fallbackError) {
        logManagerApp(`Electron本体からの停止要求も失敗: ${fallbackError.message}`);
      }
    }

    const released = await waitUntilModelReleased(initialStatus);
    if (!released) throw releaseError || new Error('3分以内にモデルとAPIの待受停止を確認できませんでした。');

    shutdownRetryCount = 0;
    allowWindowClose = true;
    allowAppQuit = true;
    if (!mainWindow.isDestroyed()) mainWindow.close();
    app.quit();
  } catch (error) {
    // 終了確認後は二次エラーポップアップや失敗画面を出さない。
    // モデル停止処理を再試行しながら、renderer の「シャットダウンしています」表示を保つ。
    console.error(`${APP_NAME}: shutdown is still waiting: ${error?.message || error}`);
    logManagerApp(`終了確認に失敗 (${shutdownRetryCount + 1}/3): ${error?.message || error}`);
    if (!mainWindow || mainWindow.isDestroyed()) return;
    shutdownRetryCount += 1;
    if (shutdownRetryCount >= 3) {
      const choice = await dialog.showMessageBox(mainWindow, {
        type: 'warning',
        title: DISPLAY_NAME,
        message: 'モデル停止を確認できませんでした。',
        detail: '「管理ウィンドウだけ閉じる」を選ぶと画面を閉じます。モデルやAPIが残っている場合も、管理サーバーは画面終了後に停止を試みます。',
        buttons: ['終了画面に戻る', '管理ウィンドウだけ閉じる'],
        defaultId: 0,
        cancelId: 0,
        noLink: true,
      });
      if (choice.response === 1) {
        logManagerApp('停止確認を3回失敗したため、利用者の選択で管理ウィンドウを閉じます');
        allowWindowClose = true;
        allowAppQuit = true;
        if (!mainWindow.isDestroyed()) mainWindow.close();
        app.quit();
        return;
      }
      shutdownRetryCount = 0;
      releaseConfirmed = false;
      closeFlowActive = false;
      return;
    }
    closeFlowActive = false;
    setTimeout(() => {
      if (!closeFlowActive && mainWindow && !mainWindow.isDestroyed()) {
        void confirmReleaseAndQuit();
      }
    }, 1000);
  }
}

function createWindow() {
  managerUrl = requestedManagerUrl();
  checkLocalManagerUrl(managerUrl);

  mainWindow = new BrowserWindow({
    title: WINDOW_TITLE,
    width: windowSize.width,
    height: windowSize.height,
    ...(visibleWindowPosition() || {}),
    minWidth: 390,
    minHeight: 560,
    resizable: true,
    maximizable: false,
    icon: path.join(__dirname, 'local-llm-dock-icon.png'),
    alwaysOnTop,
    show: false,
    backgroundColor: '#111827',
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  mainWindow.webContents.on('will-navigate', (event, destination) => {
    try {
      checkLocalManagerUrl(new URL(destination));
    } catch (_) {
      logManagerApp(`localhost以外への遷移を拒否: ${destination}`);
      event.preventDefault();
    }
  });
  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, _validatedURL, isMainFrame) => {
    if (!isMainFrame || errorCode === -3 || initialLoadRecoveryStarted || recoveryNavigationActive || allowAppQuit) return;
    initialLoadRecoveryStarted = true;
    logManagerApp(`管理画面の読み込みに失敗 (${errorCode}: ${errorDescription})。管理サーバーへ再接続します`);
    setImmediate(async () => {
      if (!mainWindow || mainWindow.isDestroyed() || !managerUrl) return;
      try {
        await getJson(new URL('/api/health', managerUrl), 1200);
        await mainWindow.loadURL(managerUrl.toString());
        return;
      } catch (_) {}
      try {
        await recoverManagerServer();
      } catch (error) {
        managerHealthLostAt = Date.now() - 10_001;
        logManagerApp(`初回接続時の自動復旧に失敗しました。監視処理で再試行します: ${error.message}`);
      }
    });
  });
  mainWindow.once('ready-to-show', () => mainWindow.show());
  mainWindow.on('resize', scheduleWindowSizeSave);
  mainWindow.on('move', scheduleWindowSizeSave);
  { const b = mainWindow.getBounds(); logManagerApp(`ウィンドウの位置: x=${b.x} y=${b.y} 大きさ ${b.width}x${b.height}（覚えた位置 ${windowPosition ? `${windowPosition.x},${windowPosition.y}` : 'なし'}）`); }
  mainWindow.on('close', event => {
    saveWindowSettings();
    if (allowWindowClose) return;
    event.preventDefault();
    void confirmReleaseAndQuit();
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  mainWindow.loadURL(managerUrl.toString());
}

app.on('before-quit', event => {
  if (allowAppQuit) return;
  event.preventDefault();
  if (mainWindow && !mainWindow.isDestroyed()) void confirmReleaseAndQuit();
});

app.whenReady().then(() => {
  loadWindowSettings();
  clearPreviousShutdownMarker();
  if (ELECTRON_PID_FILE) fs.writeFileSync(ELECTRON_PID_FILE, `${process.pid}\n`, { mode: 0o600 });
  createWindow();
  setInterval(() => { void monitorManagerAndModel(); }, 3000);
  setInterval(postManagerHeartbeat, 2000);
});

app.on('activate', () => {
  if (!app.isReady()) return;
  if (mainWindow) mainWindow.show();
  else if (!allowAppQuit) createWindow();
});

app.on('will-quit', () => {
  if (!ELECTRON_PID_FILE) return;
  try {
    if (Number(fs.readFileSync(ELECTRON_PID_FILE, 'utf8').trim()) === process.pid) fs.unlinkSync(ELECTRON_PID_FILE);
  } catch (_) {}
});
