const $ = id => document.getElementById(id);
// ESP の欄は、使用モデルの一覧の ESP 対応モデル（Qwen3.8 Flash Next）の行の、名前の右に置く（2026-11-16）。
// 一覧を作り直すと行ごと外れるので、要素をここで持っておく
const espControl = $('esp-control');
const points = [];
// グラフの CPU は、一覧のモデルごとに 1 本ずつ描く（並び順に色を割り当てる。2026-11-16）
// 色は互いに別の系統にする（青・橙・紫・黒・水色・茶。緑 RAM・赤 FLUX2・黄 NET とも重ならない。2026-11-16）
const CPU_COLORS = ['#2563eb', '#f97316', '#9333ea', '#111827', '#06b6d4', '#78350f'];
let graphModels = [];   // [{id, color}]
// 受信・送信の速さ: 文字のやり取りは毎秒数 KB なので、1 MB/s 未満は KB/s で出す（MB/s だと 0.00 のままになる。2026-11-16）
const netUnit = mbps => mbps >= 1 ? { div: 1, name: 'MB/s', digits: 2 } : { div: 0.001, name: 'KB/s', digits: 1 };
const cpuColor = index => CPU_COLORS[index % CPU_COLORS.length];
// 凡例に出す短い名前: 量子化や版の語（Official・8bit・Q4_K_M・（…））の手前まで
const shortModelName = name => String(name).split(/\s+(?=Official|\d+bit|I?Q\d|（)|（/)[0].trim() || String(name);
let graphQueued = false;
const PREPARING_MESSAGE = 'ローカルLLMを準備中… モデルと接続を確認しています';
const INITIAL_CONNECTION_GRACE_MS = 20000;
const pageLoadedAt = Date.now();
let inFlight = false;
let approvedClose = false;
let managerDisconnected = false;
let pollTimer;
// 状態の取得とグラフの更新の間隔。ふだん 0.8 秒ごと。CPU使用率（モデル・FLUX2）のどちらかが 5% 以上の間は
// 4 倍の速さ（0.2 秒ごと）の「早送り」にし、両方が 5% 未満になって 10 秒たったら元に戻す（2026-11-12）。
// グラフの横軸は時刻で描くので、間隔が変わっても時間の幅（2 分）は同じ。管理サーバーは数値だけを 0.15 秒ごとに測り直す
const POLL_NORMAL_MS = 800, POLL_FAST_MS = 200, POLL_FAST_HOLD_MS = 10000, GRAPH_WINDOW_MS = 120000, FAST_CPU_PERCENT = 5;
let pollIntervalMs = 0, lastCpuActiveAt = 0;
function setPollInterval(ms) {
  if (ms === pollIntervalMs) return;
  pollIntervalMs = ms;
  $('activity-graph').title = `グラフの更新: ${ms / 1000}秒ごと（CPU使用率が${FAST_CPU_PERCENT}%以上の間は${POLL_FAST_MS / 1000}秒ごと＝${POLL_NORMAL_MS / POLL_FAST_MS}倍の早送り）`;
  $('graph-fast').hidden = ms !== POLL_FAST_MS;
  clearInterval(pollTimer);
  pollTimer = setInterval(() => { if (document.visibilityState === 'visible') refresh(); }, ms);
}
const IMMEDIATE_SWITCH_KEY = 'local-llm-manager-immediate-switch';
const managerToken = document.querySelector('meta[name="manager-token"]').content;

const immediateSwitchToggle = $('immediate-switch');
immediateSwitchToggle.checked = localStorage.getItem(IMMEDIATE_SWITCH_KEY) !== 'false';

function updateModelRestartNote(status = null) {
  const runningId = status?.runningModelId || window.managerSettings?.runningModelId || '';
  const selectedId = $('model-select').value;
  $('model-restart-note').hidden = immediateSwitchToggle.checked || !runningId || selectedId === runningId;
}

async function request(path, data) {
  const response = await fetch(path, {
    method: data === undefined ? 'GET' : 'POST',
    headers: data === undefined ? {} : { 'Content-Type': 'application/json', 'X-Manager-Token': managerToken },
    body: data === undefined ? undefined : JSON.stringify(data), cache: 'no-store',
  });
  const raw = await response.text();
  let result;
  try { result = JSON.parse(raw); }
  catch (_) {
    const isHtml = /^\s*<!doctype html|^\s*<html/i.test(raw);
    throw new Error(isHtml ? PREPARING_MESSAGE
      : `管理サーバーの応答を読み取れません（HTTP ${response.status}）`);
  }
  if (!response.ok) throw new Error(result.message || `HTTP ${response.status}`);
  return result;
}

// AI 操作中だけは確認ダイアログを自動で「はい」にする（操作の中身はオレンジのカーソルの吹き出しで見せる）
let aiConfirming = false;
function confirmAction(message) {
  if (aiConfirming) return true;
  return window.confirm(message);
}

let busyNow = false;
function setBusy(busy, text) {
  busyNow = busy;
  document.querySelectorAll('button').forEach(button => {
    // 管理サーバーと切れている間は、管理サーバーに頼む操作（モデル再起動・管理サーバー停止）は押せない。管理サーバー再起動は押せる
    button.disabled = busy || (['start', 'stop-manager'].includes(button.id) && managerDisconnected);
  });
  if ($('model-select')) $('model-select').disabled = busy;
  document.querySelectorAll('#standby-list input').forEach(box => { box.disabled = busy; });
  if ($('esp-scale')) $('esp-scale').disabled = busy;
  if (text) $('message').textContent = text;
}

function setText(id, value) {
  const element = $(id), next = String(value);
  if (element.textContent !== next) element.textContent = next;
}

function updateEndpoint() {
  const modelName = window.managerSettings?.modelName || '選択モデル';
  const backend = window.managerSettings?.backend || 'モデルサーバー';
  $('endpoint').textContent = `${modelName} → OpenAI互換API :${$('proxy-port').value} → ${backend} :${$('server-port').value}`;
  const requestedLan = $('allow-lan').checked;
  const effectiveLan = window.managerSettings?.effectiveAllowLan === true;
  const lan = requestedLan && effectiveLan && window.managerSettings?.lanHost;
  $('api-base-url').value = `http://${lan || '127.0.0.1'}:${$('proxy-port').value}/v1`;
  $('image-api-base-url').value = `http://${lan || '127.0.0.1'}:${$('proxy-port').value}/flux2/v1`;
  $('lan-note').textContent = requestedLan
    ? (effectiveLan ? `LAN API待受とBearer認証を確認済み: ${window.managerSettings?.lanHost || 'LANアドレス不明'}:${$('proxy-port').value}` : '設定はLAN許可ですが、実際の待受と認証を確認できていません。接続情報のコピーは待ってください。')
    : '同一ネットワークからの接続を許可すると、接続元一覧がここに表示されます。';
  $('access-note').textContent = $('allow-lan').checked
    ? 'コピーした接続情報を同一ネットワークのClaudeなどへ渡してください。Bearer APIキーを含みます。'
    : 'コピーした接続情報をClaudeなどへ渡してください。接続元はこのPC上に限られ、APIキーは不要です。';
}

async function copyApiSettings() {
  if ($('allow-lan').checked && window.managerSettings?.effectiveAllowLan !== true) {
    throw new Error('LAN待受とBearer認証を実際に確認できていません。設定の適用後に再試行してください。');
  }
  const baseUrl = $('api-base-url').value;
  const imageBaseUrl = $('image-api-base-url').value;
  const model = $('api-model-name').value;
  const credentials = $('allow-lan').checked ? await request('/api/credentials', {}) : null;
  const apiKey = credentials?.apiToken || 'not-needed';
  const payload = JSON.stringify({
    purpose: 'このWindows PCで起動中のローカルLLMをOpenAI互換APIで呼び出す',
    base_url: baseUrl, model, api_key: apiKey,
    compatibility: 'OpenAI Chat Completions API (/chat/completions)',
    requirement: $('allow-lan').checked ? '同一ネットワーク内から接続できます。APIキーをAuthorization Bearerで送ってください。管理ウィンドウが開いている必要があります。' : '呼び出すAI/ツールもこのPC上で動作し、管理ウィンドウが開いていること',
    ...(lastStatus?.flux2Supported === false ? {} : { image_api: {
      base_url: imageBaseUrl,
      compatibility: 'OpenAI Images API (/images/generations)。Qwen3.8 Flash Next と Qwen3.6 froggeric（FLUX.2 連携あり）のときに使えます。画像はこのMacに保存されません',
      example: `curl ${imageBaseUrl}/images/generations -H 'Authorization: Bearer ${apiKey}' -H 'Content-Type: application/json' -d '{"prompt":"a cat","size":"1024x1024","response_format":"b64_json"}'`,
    } }),
    example: `curl ${baseUrl}/chat/completions -H 'Authorization: Bearer ${apiKey}' -H 'Content-Type: application/json' -d '{"model":"${model}","messages":[{"role":"user","content":"こんにちは"}]}'`,
  }, null, 2);
  try { await navigator.clipboard.writeText(payload); }
  catch (_) {
    const field = document.createElement('textarea'); field.value = payload;
    field.style.position = 'fixed'; field.style.opacity = '0'; document.body.appendChild(field);
    field.select(); const copied = document.execCommand('copy'); field.remove();
    if (!copied) throw new Error('クリップボードへコピーできませんでした');
  }
  $('copy-status').textContent = 'コピーしました';
  setTimeout(() => { $('copy-status').textContent = ''; }, 2500);
}

function renderYaRN(s) {
  const badge = $('yarn-status');
  badge.hidden = s.features?.yarn !== true;
  if (badge.hidden) return;
  const state = s.yarnState;
  if (state === 'on' || state === 'off') {
    const factor = state === 'on' && Number(s.yarnFactor) > 0 ? ` ×${s.yarnFactor}` : '';
    const runtime = s.yarnRuntimeLoaded ? '稼働モデル設定' : '設定ファイル';
    badge.textContent = `YaRN: ${state === 'on' ? 'ON' : 'OFF'}${factor}`;
    badge.title = `${runtime}から読み取った rope_type の値です`;
    badge.className = `yarn-status ${state}`;
  } else {
    badge.textContent = 'YaRN: 不明';
    badge.title = 'モデルのconfig.jsonを読み取れません';
    badge.className = 'yarn-status unknown';
  }
}

function renderDFlash2(s) {
  const badge = $('dflash2-status');
  badge.hidden = s.features?.dflash2 !== true;
  if (badge.hidden) return;
  const state = ['on', 'off'].includes(s.dflash2State) ? s.dflash2State : 'unknown';
  badge.textContent = `DFlash2: ${state === 'on' ? 'ON' : state === 'off' ? 'OFF' : '確認中'}`;
  badge.title = state === 'unknown' ? '稼働中サーバーの起動ログから状態を確認できません' : '稼働中サーバーの起動ログで実際のドラフター状態を確認済み';
  badge.className = `yarn-status ${state}`;
}

const ESP_SCALES = ['off', '1.0', '1.5', '2.0'];
let lastStatus = null;
// モデルの一覧。チェック＝待機（監視プロキシだけを立て、API に依頼が来たときにモデルを読み込む）。名前を押すと、そのモデルを下に表示する。
// 要素 ID は standby-<モデルID>・show-<モデルID>（モデル ID の _ は - に置き換える。AI 操作の target に使える形）
const standbySlug = id => String(id).toLowerCase().replace(/[^a-z0-9]+/g, '-');
// 名前に重ねたときに出す説明（2026-11-16）。Strata のように必ず使う仕組みは、状態の行ではなくここに書く
function modelTip(m) {
  const f = m.features || {};
  const lines = [m.name, ''];
  if (f.strata) lines.push('Strata: ON（必須。このモデルは Strata エンジンでだけ動く。OFF にはできない）');
  if (f.esp) lines.push('ESP: 倍率は名前の右の ESP 欄で選ぶ（変えるとモデルを再起動して適用）');
  if (f.yarn) lines.push('YaRN: 対応（長い文脈に伸ばせる）');
  if (f.dflash2) lines.push('DFlash2: 対応（下書きモデルで生成を速くする）');
  for (const d of m.description || []) lines.push(`・${d}`);
  lines.push('', `API: http://127.0.0.1:${m.proxyPort}/v1 ・モデル名 ${m.apiModel}`, '名前を押すと、このモデルの状態を下に表示します');
  return lines.join('\n');
}

function renderStandby(s) {
  const list = $('standby-list');
  const rows = s.standbyModels || [];
  const ids = rows.map(m => `${m.id}=${m.name}`).join('|');
  if (list.dataset.ids !== ids) {
    list.dataset.ids = ids;
    list.replaceChildren(...rows.map(m => {
      const row = document.createElement('div'); row.className = 'standby-row'; row.dataset.id = m.id;
      const box = document.createElement('input'); box.type = 'checkbox'; box.id = `standby-${standbySlug(m.id)}`;
      box.setAttribute('aria-label', `${m.name} を待機にする`);
      box.addEventListener('change', () => {
        const enabled = box.checked;
        if (!enabled && !confirmAction(`${m.name} の待機をやめ、モデルとプロキシを停止します。処理中の生成は中断されます。続けますか？`)) { box.checked = true; return; }
        box.dataset.pending = '1';
        perform('/api/standby', {modelId: m.id, enabled}, enabled ? `${m.name} を待機に入れています…` : `${m.name} を停止しています…`)
          .finally(() => { delete box.dataset.pending; });
      });
      const name = document.createElement('button'); name.type = 'button'; name.className = 'standby-name'; name.id = `show-${standbySlug(m.id)}`;
      name.textContent = m.name;
      const key = document.createElement('i'); key.className = 'standby-cpu-key'; key.style.background = cpuColor(rows.indexOf(m)); key.title = 'グラフの CPU の線の色';
      name.prepend(key); name.title = modelTip(m);
      name.addEventListener('click', () => {
        if ($('model-select').value === m.id) return;
        $('model-select').value = m.id;
        $('model-select').dispatchEvent(new Event('change', { bubbles: true }));
      });
      const stateText = document.createElement('span'); stateText.className = 'standby-state'; stateText.id = `state-${standbySlug(m.id)}`;
      row.append(box, name, stateText);
      return row;
    }));
  }
  // ESP の欄を ESP 対応モデルの行の、名前のすぐ右へ（行が無ければ一覧の外に置いて隠す）
  const espId = ((s.models || []).find(m => m.esp === true) || {}).id;
  const espRow = [...list.children].find(x => x.dataset.id === espId);
  if (espRow) { if (espControl.parentElement !== espRow) espRow.querySelector('.standby-name').after(espControl); }
  else if (espControl.parentElement !== list.parentElement) list.after(espControl);
  const minutes = Math.round((s.idleStopSeconds || 0) / 60);
  $('standby-caption').textContent = minutes > 0 ? `使用モデル（チェック＝待機・${minutes}分使わなければメモリ解放）` : '使用モデル（チェック＝待機）';
  for (const m of rows) {
    const row = [...list.children].find(x => x.dataset.id === m.id);
    if (!row) continue;
    const box = row.querySelector('input'), stateText = row.querySelector('.standby-state');
    row.classList.toggle('selected', m.id === s.modelId);
    if (!box.dataset.pending && !busyNow) box.checked = Boolean(m.enabled);
    let text = 'OFF', cls = '';
    if (s.startingModelId === m.id) { text = '起動中…'; cls = 'starting'; }
    else if (m.proxy && m.loaded) { text = `読み込み済み${Number.isFinite(m.memoryGB) ? ` ${m.memoryGB.toFixed(1)}GB` : ''}`; cls = 'loaded'; }
    else if (m.proxy) { text = '待機中（メモリ 0）'; cls = 'waiting'; }
    else if (m.enabled) { text = '停止'; }
    if (stateText.textContent !== text) stateText.textContent = text;
    stateText.className = `standby-state ${cls}`.trim();
  }
}

function renderESP(s) {
  const control = espControl;
  // ESP はプルダウンで選んでいるモデルが ESP 対応（今は Qwen3.8 Flash Next だけ）のときだけ出す。
  // 選んだ瞬間に隠せるよう、サーバーの返事を待たずにプルダウンの値で判断する
  const chosen = (s.models || []).find(m => m.id === $('model-select').value);
  control.hidden = !(chosen ? chosen.esp === true : s.features?.esp === true) || s.features?.esp !== true;
  if (control.hidden) return;
  // espState: on / off = 実行中エンジンの引数から確認、stopped = モデル停止中、unknown = 確認できない
  const state = ['on', 'off', 'stopped'].includes(s.espState) ? s.espState : 'unknown';
  const select = $('esp-scale');
  const scale = ESP_SCALES.includes(s.espScale) ? s.espScale : 'off';
  const saved = ESP_SCALES.includes(s.espSavedScale) ? s.espSavedScale : scale;
  // 操作中（確認ダイアログ・適用中）は利用者の選択を上書きしない
  if (!select.dataset.pending && select.value !== scale) select.value = scale;
  select.dataset.appliedScale = scale;
  select.disabled = Boolean(s.starting || s.operation);
  const label = v => (v === 'off' ? 'OFF' : v);
  control.title = state === 'on' || state === 'off'
    ? `実行中エンジンのESP倍率: ${label(scale)}${saved !== scale ? `（保存値 ${label(saved)} は次の起動で適用）` : ''}。変更するとモデルを再起動して適用します`
    : state === 'stopped' ? `ESP倍率: ${label(saved)}（モデル停止中。次の起動で適用）`
    : `ESP倍率: 保存値 ${label(saved)}。実行中エンジンの倍率を確認できません`;
}

function renderFlux2(s) {
  if (s.flux2Supported === false) {
    // Windows 版: FLUX.2 連携は無い。同じ場所に GPU 全体の VRAM（nvidia-smi）を出す
    $('image-api-row').hidden = true;
    const badge = $('flux2-status'), g = s.gpu;
    if (!g || !(Number(g.totalGB) > 0)) {
      badge.textContent = 'VRAM: N/A'; badge.className = 'yarn-status unknown';
      badge.title = 'nvidia-smi で GPU を読めません（NVIDIA の GPU とドライバが要ります）';
      return;
    }
    const used = Number(g.usedGB) || 0, total = Number(g.totalGB);
    badge.textContent = `VRAM: ${used.toFixed(1)} / ${total.toFixed(1)} GB`;
    badge.className = `yarn-status ${used / total >= 0.97 ? 'off' : 'on'}`;
    badge.title = `${g.name || 'GPU'} 全体の VRAM 使用量（ほかのアプリの分も入る。Windows ではプロセスごとの VRAM は取れない）`;
    return;
  }
  const state = String(s.flux2State || 'unloaded');
  const labels = { unloaded: '待機', loading: 'ロード中', loaded: 'ロード済', generating: '生成中', unloading: '解放中', error: 'エラー' };
  const badge = $('flux2-status');
  const held = Number(s.flux2HeldCount) || 0;
  badge.textContent = `FLUX2: ${labels[state] || '不明'}${state === 'loaded' && Number(s.flux2UnloadInSeconds) > 0 ? ` ${s.flux2UnloadInSeconds}s` : ''}${held > 0 ? ` / 受け渡し待ち ${held}枚` : ''}`;
  badge.className = `yarn-status ${['loaded', 'generating'].includes(state) ? 'on' : state === 'error' ? 'off' : 'unknown'}`;
  badge.title = `画像生成Toolから呼ばれた時だけロードし、最後の生成から10分でアンロードします。使用モデル選択には入りません。画像はこのMacのSSDに保存せず、メモリに30分だけ置きます（受け渡し待ち ${held}枚・${Number(s.flux2HeldMB) || 0} MB）。`;
}

function renderNetworkState(s) {
  const badge = $('lan-effective');
  const labels = {
    active: ['NET: OK', 'active'],
    off: ['NET: N/A', 'off'],
    not_listening: ['NET: N/A', 'off'],
    auth_failed: ['NET: ERROR', 'error'],
    unexpected_lan: ['NET: ERROR', 'error'],
  };
  const [label, className] = labels[s.effectiveNetworkState] || ['NET: N/A', 'off'];
  badge.textContent = label;
  badge.className = `network-status ${className}`.trim();
  badge.title = `proxy=${(s.proxyListeners || []).join(', ') || '待受なし'}; model=${(s.serverListeners || []).join(', ') || '待受なし'}; 認証=${s.authCheck || '不明'}`;
}

async function refresh() {
  if (inFlight || approvedClose) return;
  inFlight = true;
  try {
    const s = await request('/api/status');
    managerDisconnected = false;
    renderYaRN(s);
    renderNetworkState(s);
    if (!busyNow) { $('start').disabled = false; $('stop-manager').disabled = false; }
    $('status-title').classList.remove('disconnected');
    const selector = $('model-select');
    const models = s.models || [];
    if (selector && selector.dataset.ids !== models.map(m => m.id).join(',')) { selector.dataset.ids = models.map(m => m.id).join(','); selector.replaceChildren(...models.map(m => { const o=document.createElement('option'); o.value=m.id; o.textContent=m.name; return o; })); }
    if (selector && s.modelId) selector.value = s.modelId;
    renderStandby(s);
    if (!window.managerSettings) window.managerSettings = {};
    window.managerSettings.runningModelId = s.runningModelId || '';
    updateModelRestartNote(s);
    const modelChanged = window.managerSettings && window.managerSettings.modelId !== s.modelId;
    if (s.apiModel) $('api-model-name').value = s.apiModel;
    if (window.managerSettings) {
      window.managerSettings.allowLan = s.allowLan;
      window.managerSettings.lanHost = s.lanHost;
      window.managerSettings.modelName = s.modelName;
      window.managerSettings.modelId = s.modelId;
      window.managerSettings.backend = s.backend;
      window.managerSettings.supportsLan = s.supportsLan;
      window.managerSettings.effectiveAllowLan = s.effectiveAllowLan;
    }
    if (modelChanged) {
      $('proxy-port').value = s.proxyPort;
      $('server-port').value = s.serverPort;
      $('allow-lan').checked = Boolean(s.allowLan);
    }
    updateEndpoint();
    renderDFlash2(s);
    lastStatus = s;
    renderESP(s);
    renderFlux2(s);
    $('allow-lan').disabled = s.supportsLan === false;
    $('proxy-port-label').textContent = s.proxyPortLabel || 'OpenAI互換APIポート';
    $('server-port-label').textContent = s.serverPortLabel || `${s.backend || 'モデル'}サーバーポート`;
    renderConnections(s.clients || []);
    if (s.profileErrors?.length && !$('message').textContent.startsWith('管理サーバーを復旧できませんでした')) {
      const first = String(s.profileErrors[0]).split(':').slice(-1)[0].trim();
      $('message').textContent = `モデル設定を読み込めない項目があります: ${first}`;
    }
    const mark = $('status-mark');
    const runningReady = Boolean(s.proxy && s.model && s.runningModelId);
    const pending = runningReady && s.runningModelId !== s.modelId;
    if (runningReady) {
      if ([PREPARING_MESSAGE, 'モデルの起動を確認しています…', 'ローカルLLMの接続を確認しています…', '管理サーバーの起動を確認しています…'].includes($('message').textContent)) $('message').textContent = '管理サーバーに接続しました。モデルが利用できます。';
      if (mark.className !== 'mark ready') mark.className = 'mark ready';
      setText('status-title', pending
        ? `常駐中：${s.runningModelName || '稼働中モデル'}が応答しています（選択モデルは再起動待ち）`
        : `常駐中：${s.runningModelName || s.modelName || 'モデル'}`);
      setText('status-detail', pending ? '選択モデルは次のモデル再起動で有効になります' : 'モデルと管理サーバーが応答しています');
    } else if (s.starting) {
      $('message').textContent = 'モデルの起動を確認しています…';
      if (mark.className !== 'mark partial') mark.className = 'mark partial';
      setText('status-title', 'モデルを起動しています');
      setText('status-detail', '初回ロードには数分かかる場合があります');
    } else if (s.proxy && !s.model && s.runningModelId) {
      // 監視プロキシだけが残り、モデルは使われなかったのでメモリから降りている（Flash Next は 1 時間。2026-11-15）
      if ($('message').textContent === 'ローカルLLMの接続を確認しています…') $('message').textContent = '';
      if (mark.className !== 'mark partial') mark.className = 'mark partial';
      setText('status-title', `待機中：${s.runningModelName || s.modelName || 'モデル'}はメモリから降りています`);
      setText('status-detail', 'メモリは使っていません。API に依頼が来るとモデルを読み込みます（1〜2分）');
    } else if (s.proxy || s.model) {
      $('message').textContent = 'ローカルLLMの接続を確認しています…';
      if (mark.className !== 'mark partial') mark.className = 'mark partial';
      setText('status-title', '一部のサービスが起動しています');
      setText('status-detail', `プロキシ ${s.proxy ? '応答中' : '停止'} / モデル ${s.model ? '応答中' : '停止'}`);
    } else {
      const nextClass = s.error ? 'mark error' : 'mark idle';
      if (mark.className !== nextClass) mark.className = nextClass;
      setText('status-title', s.error ? '起動に失敗しました' : `停止中：${s.modelName || 'モデル'}は待機していません`);
      setText('status-detail', s.error ? s.error.slice(-180) : 'チェックを入れると待機に入ります（APIに依頼が来たときにモデルを読み込みます）');
    }
    const memoryLabel = $('memory-label');
    const memoryUnavailable = !['process', 'model', 'model_processes'].includes(s.memoryScope);
    // 上の数字とグラフは、待機中のモデルすべての合計（どのモデルが使われても動く。2026-11-15）。モデルごとの RAM は一覧の右に出す
    const hasAll = Number.isFinite(Number(s.allMemoryGB));
    memoryLabel.textContent = hasAll ? 'モデル合計 RAM' : 'モデル単体 RAM';
    memoryLabel.title = hasAll ? '読み込まれているモデル（llama-server）すべてのワーキングセットの合計です（タスクマネージャーの「メモリ」に近い測り方）。PC全体のRAMではありません。GPU に載せた分は右下の VRAM に出ます。'
      : memoryUnavailable ? 'このエンジンはモデル単体のRAM割当量を公開していません。PC全体のRAMは表示しません。' : 'モデルサーバーが使っているメモリです。';
    const ram = Number(hasAll ? s.allMemoryGB : s.memoryGB), totalRam = Number(s.totalMemoryGB);
    const hasMemory = (hasAll || !memoryUnavailable) && Number.isFinite(ram) && ram >= 0 && Number.isFinite(totalRam) && totalRam > 0;
    const cpu = Number(hasAll ? s.allCpuPercent : s.cpuPercent) || 0;
    setText('cpu-value', `${cpu.toFixed(0)}%`);
    setText('memory-value', hasMemory ? `${ram.toFixed(1)} GB` : 'N/A');
    // Windows 版は FLUX2 の欄に GPU（使用率・VRAM）を出す
    const fluxCpu = Number(s.flux2Supported === false ? s.gpu?.utilPercent : s.flux2CpuPercent) || 0;
    const fluxRam = Number(s.flux2Supported === false ? s.gpu?.usedGB : s.flux2MemoryGB) || 0;
    const vramTotal = s.flux2Supported === false ? Number(s.gpu?.totalGB) || 0 : 0;
    const netRx = Number(hasAll ? s.allNetRxMBps : s.netRxMBps) || 0, netTx = Number(hasAll ? s.allNetTxMBps : s.netTxMBps) || 0;
    setText('flux2-cpu', `${fluxCpu.toFixed(0)}%`);
    setText('flux2-memory', `${fluxRam.toFixed(1)} GB`);
    { const u = netUnit(Math.max(netRx, netTx)); setText('net-value', `${(netRx / u.div).toFixed(u.digits)} / ${(netTx / u.div).toFixed(u.digits)} ${u.name}`); }
    const now = Date.now();
    const cpuBy = {};
    graphModels = (s.standbyModels || []).map((m, i) => { cpuBy[m.id] = Number(m.cpuPercent) || 0; return { id: m.id, color: cpuColor(i) }; });
    renderCpuLegend(s.standbyModels || [], cpuBy);
    points.push({ t: now, cpuBy, ramGB: hasMemory ? ram : 0, totalRamGB: Number.isFinite(totalRam) && totalRam > 0 ? totalRam : 0, cpu, fluxRamGB: fluxRam, vramTotalGB: vramTotal, fluxCpu, netRx, netTx });
    while (points.length && now - points[0].t > GRAPH_WINDOW_MS) points.shift();
    // Windows 版の GPU 使用率は GPU 全体の値（ほかのアプリの分も入る）。モデルが読み込まれているときだけ早送りの条件にする
    const fluxBusy = fluxCpu >= FAST_CPU_PERCENT && (s.flux2Supported !== false || (s.standbyModels || []).some(m => m.loaded));
    if (cpu >= FAST_CPU_PERCENT || fluxBusy) lastCpuActiveAt = now;
    setPollInterval(now - lastCpuActiveAt < POLL_FAST_HOLD_MS ? POLL_FAST_MS : POLL_NORMAL_MS);
    queueGraph();
  } catch (error) {
    managerDisconnected = true;
    $('stop-manager').disabled = true;
    $('start').disabled = true;
    const isStartupConnectionError = error.message.startsWith(PREPARING_MESSAGE)
      || /^(Failed to fetch|Load failed|NetworkError)/i.test(error.message);
    const waitingForInitialConnection = isStartupConnectionError
      && Date.now() - pageLoadedAt < INITIAL_CONNECTION_GRACE_MS;
    const mark = $('status-mark');
    if (waitingForInitialConnection) {
      $('message').textContent = '管理サーバーの起動を確認しています…';
      setText('status-title', '管理サーバーへ接続中…');
      setText('status-detail', '起動直後の応答を自動で再試行しています。');
      $('status-title').classList.remove('disconnected');
      if (mark.className !== 'mark partial') mark.className = 'mark partial';
    } else {
      setText('status-title', '管理サーバーに接続できません');
      $('status-title').classList.add('disconnected');
      setText('status-detail', error.message);
      if (mark.className !== 'mark error') mark.className = 'mark error';
    }
  } finally { inFlight = false; }
}

function renderCpuLegend(rows, cpuBy) {
  const box = $('cpu-legend');
  if (!box) return;
  const ids = rows.map(m => `${m.id}=${m.name}`).join('|');
  if (box.dataset.ids !== ids) {
    box.dataset.ids = ids;
    const head = document.createElement('span'); head.textContent = 'CPU:';
    box.replaceChildren(head, ...rows.map((m, i) => {
      const item = document.createElement('span'); item.dataset.id = m.id; item.title = `${m.name} の CPU`;
      const key = document.createElement('i'); key.style.background = cpuColor(i);
      const label = document.createElement('span'); label.textContent = shortModelName(m.name);
      const value = document.createElement('b'); value.className = 'cpu-legend-value';
      item.append(key, label, value);
      return item;
    }));
  }
  for (const item of box.children) {
    if (!item.dataset.id) continue;
    const text = `${(cpuBy[item.dataset.id] || 0).toFixed(0)}%`;
    if (item.lastChild.textContent !== text) item.lastChild.textContent = text;
  }
}

function queueGraph() {
  if (graphQueued) return;
  graphQueued = true;
  requestAnimationFrame(() => { graphQueued = false; drawGraph(); });
}

function drawGraph() {
  const canvas = $('activity-graph'), rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const dpr = window.devicePixelRatio || 1;
  const pixelWidth = Math.round(rect.width * dpr), pixelHeight = Math.round(rect.height * dpr);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth; canvas.height = pixelHeight;
  }
  const ctx = canvas.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const w = rect.width, h = rect.height, pad = { left: 28, right: 29, top: 8, bottom: 16 };
  const pw = w - pad.left - pad.right, ph = h - pad.top - pad.bottom;
  ctx.clearRect(0, 0, w, h); ctx.font = '9px -apple-system, sans-serif'; ctx.lineWidth = 1;
  const ramMax = Math.max(1, ...points.map(p => p.totalRamGB));
  // VRAM の線は GPU の VRAM 全体を上端にする（RAM と同じ目盛りだと低く張り付く。Windows 版）
  const vramMax = Math.max(0, ...points.map(p => p.vramTotalGB || 0)) || ramMax;
  for (let i = 0; i <= 2; i++) {
    const y = pad.top + ph * i / 2; ctx.strokeStyle = '#e2e8f0'; ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(w - pad.right, y); ctx.stroke();
    ctx.fillStyle = '#64748b'; ctx.fillText(`${(ramMax * (1 - i / 2)).toFixed(1)} GB`, 1, y + 3); ctx.fillText(`${100 - i * 50}%`, w - 27, y + 3);
  }
  const netMax = Math.max(0.002, ...points.map(p => Math.max(p.netRx, p.netTx))) * 1.15;   // 目盛りの下限は 2 KB/s（1 MB/s だと文字のやり取りが線に出ない）
  const cpuLines = graphModels.length ? graphModels.map(m => [p => (p.cpuBy || {})[m.id] || 0, 100, m.color]) : [['cpu', 100, '#2563eb']];
  for (const [key, max, color] of [['ramGB', ramMax, '#16a34a'], ...cpuLines, ['fluxRamGB', vramMax, '#fb7185'], ['fluxCpu', 100, '#dc2626'], ['netRx', netMax, '#ca8a04'], ['netTx', netMax, '#facc15']]) {
    if (points.length < 2) continue;
    ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.beginPath();
    const latest = points[points.length - 1].t;
    points.forEach((p, i) => {
      const x = pad.left + pw * (1 - (latest - p.t) / GRAPH_WINDOW_MS), y = pad.top + ph * (1 - Math.min(max, Math.max(0, typeof key === 'function' ? key(p) : p[key])) / max);
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    }); ctx.stroke();
  }
  ctx.fillStyle = '#0891b2'; { const u = netUnit(netMax); ctx.fillText(`NET ${(netMax / u.div).toFixed(1)} ${u.name}`, pad.left + 4, pad.top + 9); }
  ctx.fillStyle = '#64748b'; ctx.fillText(`${GRAPH_WINDOW_MS / 60000}分前`, pad.left, h - 2); ctx.fillText('現在', w - pad.right - 20, h - 2);
}

// 成功なら true を返す（呼び出し側が失敗時にダイアログを閉じないため）
async function perform(path, body, label) {
  setBusy(true, label);
  let ok = false;
  try { const result = await request(path, body); $('message').textContent = result.message; ok = true; }
  catch (error) { $('message').textContent = error.message; }
  await refresh(); setBusy(false);
  return ok;
}

function renderConnections(clients = []) {
  const list = $('connection-list');
  const items = clients.length ? clients.map(c => `${c.address} — ${c.requests}回（最終 ${new Date(c.lastSeen * 1000).toLocaleTimeString('ja-JP')}）`) : ['直近10分のAPI接続はありません'];
  const signature = items.join('\n');
  if (list.dataset.signature === signature) return;
  list.dataset.signature = signature;
  list.replaceChildren(...items.map(text => { const li = document.createElement('li'); li.textContent = text; return li; }));
}

// 「モデル再起動」と「管理サーバー再起動」は別のボタン（2026-11-12。以前は 1 つのボタンが接続の状態で名前と動きを変えていた）
$('start').addEventListener('click', () => {
  if (managerDisconnected) return;
  perform('/api/restart', {}, 'モデルを再起動しています…');
});
$('restart-manager').addEventListener('click', async () => {
  if (!window.localLLMWindow?.recoverManager) {
    $('message').textContent = '管理ウィンドウを再起動できません。起動用の .bat ファイルを実行してください。';
    return;
  }
  setBusy(true, '管理サーバーを再起動しています…');
  try {
    const result = await window.localLLMWindow.recoverManager();
    $('message').textContent = result.message;
  } catch (error) {
    $('message').textContent = error.message;
  } finally {
    setBusy(false);
  }
});
$('stop-manager').addEventListener('click', () => {
  perform('/api/close', {}, '管理サーバーとモデルを停止しています…');
});
$('restart-app').addEventListener('click', async () => {
  if (!window.localLLMWindow?.restartApp) {
    $('message').textContent = 'アプリ再起動機能を利用できません。起動用の .bat ファイルから起動してください。';
    return;
  }
  if (!confirmAction('管理ウィンドウと管理サーバーを終了して再起動します。モデルもいったん停止します。続けますか？')) return;
  setBusy(true, 'アプリ、管理サーバー、モデルを終了して再起動しています…');
  window.managerBeginShutdown();
  try {
    const result = await window.localLLMWindow.restartApp();
    $('shutdown-label').textContent = result.message;
  } catch (error) {
    $('shutdown-overlay').hidden = true;
    setBusy(false, error.message);
  }
});
$('open-settings').addEventListener('click', () => { $('settings-dialog').hidden = false; });
$('copy-api').addEventListener('click', () => copyApiSettings().catch(error => { $('copy-status').textContent = error.message; }));
$('cancel-settings').addEventListener('click', () => { $('settings-dialog').hidden = true; });
// 表示するモデルを変えるだけ（起動・停止はしない。待機はチェックで決める。2026-11-15）
$('model-select').addEventListener('change', () => {
  if (lastStatus) renderESP(lastStatus);
  perform('/api/select-model', {modelId: $('model-select').value}, '表示するモデルを切り替えています…');
});
$('esp-scale').addEventListener('change', async event => {
  const select = event.currentTarget;
  const nextScale = select.value;
  const previousScale = ESP_SCALES.includes(select.dataset.appliedScale) ? select.dataset.appliedScale : 'off';
  const label = v => (v === 'off' ? 'OFF' : v);
  select.dataset.pending = '1';
  try {
    if (!confirmAction(`ESP倍率を ${label(nextScale)} に変更するため、モデルを再起動します。処理中の生成は中断されます。続けますか？`)) {
      select.value = previousScale;
      return;
    }
    setBusy(true, `ESP ${label(nextScale)} を適用するためモデルを再起動しています…`);
    try {
      const result = await request('/api/esp-scale', { scale: nextScale });
      $('message').textContent = result.message;
    } catch (error) {
      $('message').textContent = error.message;
      select.value = previousScale;
    }
  } finally {
    delete select.dataset.pending;
    await refresh();
    setBusy(false);
  }
});
$('apply').addEventListener('click', () => perform('/api/apply', {
  proxyPort: $('proxy-port').value, serverPort: $('server-port').value, allowLan: $('allow-lan').checked,
}, '設定を保存して再起動しています…').then(ok => { if (ok) $('settings-dialog').hidden = true; }));
$('proxy-port').addEventListener('input', updateEndpoint); $('server-port').addEventListener('input', updateEndpoint);
$('allow-lan').addEventListener('change', updateEndpoint);
$('always-on-top').addEventListener('change', async () => {
  const toggle = $('always-on-top');
  try {
    if (!window.localLLMWindow?.setAlwaysOnTop) throw new Error('Electronウィンドウ設定APIを利用できません');
    const result = await window.localLLMWindow.setAlwaysOnTop(toggle.checked);
    toggle.checked = result.enabled;
  } catch (error) {
    toggle.checked = !toggle.checked;
    $('copy-status').textContent = error.message;
  }
});
window.addEventListener('beforeunload', event => {
  if (!approvedClose) { event.preventDefault(); event.returnValue = 'メモリを解放し終了します。'; }
});
window.managerBeginShutdown = () => {
  const overlay = $('shutdown-overlay');
  $('settings-dialog').hidden = true;
  overlay.hidden = false;
  document.querySelectorAll('button').forEach(button => { button.disabled = true; });
};
window.managerPrepareForProcessExit = () => {
  approvedClose = true;
  window.managerBeginShutdown();
};
window.managerShowRecoveryError = message => {
  $('message').textContent = `管理サーバーを復旧できませんでした。画面は開いたままです。${message ? ` ${message}` : ''}`;
};
window.managerCloseAndRelease = async () => {
  window.managerBeginShutdown();
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  approvedClose = true;
  try { return await request('/api/close', {}); }
  catch (error) {
    approvedClose = false;
    throw error;
  }
};
window.addEventListener('resize', queueGraph);
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') refresh();
});
request('/api/settings').then(s => {
  window.managerSettings = s;
  $('proxy-port').value = s.proxyPort;
  $('server-port').value = s.serverPort;
  $('api-model-name').value = s.apiModel || s.modelId || 'local-llm';
  $('allow-lan').checked = Boolean(s.allowLan);
  $('allow-lan').disabled = s.supportsLan === false;
  $('proxy-port-label').textContent = s.proxyPortLabel || 'OpenAI互換APIポート';
  $('server-port-label').textContent = s.serverPortLabel || `${s.backend || 'モデル'}サーバーポート`;
  updateEndpoint();
}).catch(error => { $('message').textContent = error.message; });
if (window.localLLMWindow?.getAlwaysOnTop) window.localLLMWindow.getAlwaysOnTop().then(enabled => { $('always-on-top').checked = Boolean(enabled); }).catch(() => {});
refresh(); setPollInterval(POLL_NORMAL_MS);
// 合図。タイマーが 5 秒以上遅れたら（確認ダイアログを開いていた・高負荷で固まった・スリープ）、止まっていた秒数も知らせて管理サーバーのログに残す（2026-11-24）
let lastHeartbeatTick = Date.now();
setInterval(() => {
  const now = Date.now(), gap = (now - lastHeartbeatTick) / 1000;
  lastHeartbeatTick = now;
  const body = { client: window.localLLMWindow ? 'electron' : 'browser' };
  if (gap >= 7) body.stalledSeconds = Math.round(gap - 2);
  request('/api/heartbeat', body).catch(() => {});
}, 2000);

// ── AI 用カーソル ──────────────────────────────────────────────
// AI（Claude）が画面を操作するときは、利用者のマウスを使わず、このオレンジのカーソルを動かして操作する。
// pointer-events: none なので、利用者のクリックを邪魔しない。Electron の画面だけが実行する。
const aiCursor = (() => {
  const el = document.createElement('div');
  el.id = 'ai-cursor';
  el.setAttribute('aria-hidden', 'true');
  el.innerHTML = '<svg width="22" height="26" viewBox="0 0 22 26"><path d="M2 2 L2 21 L7 16.5 L10.5 24 L14 22.5 L10.5 15 L17.5 15 Z" fill="#f97316" stroke="#7c2d12" stroke-width="1.5" stroke-linejoin="round"/></svg><span class="ai-cursor-label"></span>';
  document.body.appendChild(el);
  return el;
})();
let aiCursorHideTimer = 0;
function aiCursorMoveTo(x, y, label) {
  clearTimeout(aiCursorHideTimer);
  if (!aiCursor.classList.contains('visible')) {
    aiCursor.style.transition = 'none';
    aiCursor.style.left = `${window.innerWidth - 40}px`;
    aiCursor.style.top = `${window.innerHeight - 40}px`;
    void aiCursor.offsetWidth;
    aiCursor.style.transition = '';
    aiCursor.classList.add('visible');
  }
  aiCursor.querySelector('.ai-cursor-label').textContent = label ? `Claude: ${label}` : 'Claude';
  aiCursor.style.left = `${x}px`;
  aiCursor.style.top = `${y}px`;
  return delay(750);
}
function aiCursorHideLater() {
  clearTimeout(aiCursorHideTimer);
  aiCursorHideTimer = setTimeout(() => aiCursor.classList.remove('visible'), 4000);
}
function delay(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

async function runAiAction(action) {
  const target = document.getElementById(action.target);
  if (!target) return { ok: false, message: `画面に #${action.target} がありません` };
  if (action.action === 'read') {
    // 読むだけ（押さない）。AI が画面の表示を確かめるときに使う
    const box = target.getBoundingClientRect();
    if (box.width || box.height) await aiCursorMoveTo(box.left + Math.min(box.width / 2, 40), box.top + box.height / 2, action.label);
    const shown = !target.hidden && box.width > 0 && box.height > 0;
    const text = (['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName)) ? target.value : (target.textContent.trim() || target.title || '');
    return { ok: true, message: `${shown ? '表示' : '非表示'}: ${text}`.slice(0, 480) };
  }
  if (target.disabled) return { ok: false, message: `#${action.target} は操作できない状態です（処理中など）` };
  const box = target.getBoundingClientRect();
  await aiCursorMoveTo(box.left + Math.min(box.width / 2, 40), box.top + box.height / 2, action.label);
  aiCursor.classList.add('clicking');
  await delay(180);
  aiCursor.classList.remove('clicking');
  aiConfirming = true;
  try {
    if (action.action === 'click') target.click();
    else if (action.action === 'check') {
      if (target.checked !== Boolean(action.value)) target.click();
    } else if (action.action === 'select') {
      if (![...target.options].some(o => o.value === action.value)) return { ok: false, message: `#${action.target} に ${action.value} の選択肢がありません` };
      target.value = action.value;
      target.dispatchEvent(new Event('change', { bubbles: true }));
    }
  } finally {
    aiConfirming = false;
  }
  // 操作が始めた処理（モデル再起動など）が終わるまで待つ
  await delay(400);
  const deadline = Date.now() + 25 * 60 * 1000;
  while (busyNow && Date.now() < deadline) await delay(500);
  return { ok: true, message: $('message').textContent || '操作しました' };
}

let aiActionRunning = false;
async function pollAiAction() {
  if (aiActionRunning || !window.localLLMWindow) return;
  let action;
  try { action = (await request('/api/ai-action')).action; } catch (_) { return; }
  if (!action) return;
  aiActionRunning = true;
  let result;
  try { result = await runAiAction(action); }
  catch (error) { result = { ok: false, message: String(error?.message || error) }; }
  finally { aiActionRunning = false; aiCursorHideLater(); }
  request('/api/ai-action/done', { id: action.id, ...result }).catch(() => {});
}
setInterval(pollAiAction, 700);
