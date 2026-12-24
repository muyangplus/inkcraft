'use strict';

// Served as is, without a build step. Everything shown comes from /api/state, asked for once a second.

const TOKEN_KEY = 'inkcraft-phone-token';
const POLL_MS = 1000;
const REQUEST_TIMEOUT_MS = 4000;
// Answered only once the pen is up
const PAUSE_TIMEOUT_MS = 12000;
const STALE_MS = 5000;
const ESTOP_TRIES = 3;

const MACHINE_LABEL = {
  DISCONNECTED: '写字机未连接',
  CONNECTING: '正在连接写字机',
  IDLE: '空闲',
  JOGGING: '正在移动',
  FRAMING: '正在试跑外框',
  RUNNING: '书写中',
  HOLDING: '正在停下',
  PAUSED: '已暂停',
  PEN_CHANGE: '等待换笔',
  PAPER_CHANGE: '等待换纸',
  ALARM: '写字机报警',
  ESTOPPED: '已急停',
  ERROR: '通信出错',
};
const FRAMING_LABEL = {
  size_lines: '正在画标准线段',
  pen_trial: '正在试写',
  nib_offsets: '正在画笔尖偏移刻度',
  brush_trial: '正在试写笔锋',
};
const HINT = {
  PAUSED: '笔已抬起。请在电脑上点「续写」。',
  PEN_CHANGE: '换好笔后，请在电脑上点「换笔完成，回位续写」。',
  PAPER_CHANGE: '换好纸后，请在电脑上确认。',
  ALARM: '请到写字机旁检查，再在电脑上解锁。',
  ESTOPPED: '请到写字机旁检查，再在电脑上解锁。',
  ERROR: '请到写字机旁检查，必要时切断它的电源。',
};
const FAULTS = ['ALARM', 'ESTOPPED', 'ERROR'];
const JOB_SHOWN = ['RUNNING', 'HOLDING', 'PAUSED', 'PEN_CHANGE', 'PAPER_CHANGE', 'ALARM', 'ESTOPPED', 'ERROR'];

const $ = (id) => document.getElementById(id);

let token = null;
let last = null;
let lastOkAt = 0;
let pollTimer = 0;
let pausing = false;
let stopping = false;
let attentionId = null;

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

/** Private browsing may refuse storage; the page then works until it is closed. */
function storedToken(value) {
  try {
    if (value === null) localStorage.removeItem(TOKEN_KEY);
    else if (value !== undefined) localStorage.setItem(TOKEN_KEY, value);
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

async function request(path, body, timeoutMs = REQUEST_TIMEOUT_MS) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeoutMs);
  try {
    const res = await fetch(path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: abort.signal,
    });
    const data = await res.json();
    if (!res.ok) throw new ApiError(res.status, data.error?.message ?? `错误 ${res.status}`);
    return data;
  } finally {
    clearTimeout(timer);
  }
}

function setText(id, text) {
  const el = $(id);
  if (el.textContent !== text) el.textContent = text;
  el.hidden = !text;
}

function formatEta(seconds) {
  if (seconds < 60) return '不到 1 分钟';
  const minutes = Math.ceil(seconds / 60);
  return minutes < 60 ? `${minutes} 分钟` : `${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`;
}

function showUnpaired(title, text) {
  clearTimeout(pollTimer);
  $('paired').hidden = true;
  $('unpaired').hidden = false;
  setText('unpaired-title', title);
  setText('unpaired-text', text);
}

function forgetPairing() {
  token = null;
  storedToken(null);
  showUnpaired('需要重新扫码', '这台手机没有配对或已被移除。请在电脑上打开「手机查看」，扫描新的二维码。急停请用电脑或写字机的电源开关。');
}

function render() {
  const stale = Date.now() - lastOkAt > STALE_MS;
  $('progress').classList.toggle('is-stale', stale);
  setText(
    'link',
    stale ? '连不上电脑，下面不是最新进度。需要急停时，请直接用电脑或切断写字机电源。' : last?.mock ? '当前连接的是仿真机' : '',
  );
  $('link').classList.toggle('is-danger', stale);
  $('estop').textContent = stopping ? '正在急停…' : '急停';
  $('pause').textContent = pausing ? '正在暂停…' : '暂停';
  if (!last) return;

  const machine = last.machine_state;
  const job = last.job;
  const finished = machine === 'IDLE' && job?.job_state === 'COMPLETED';
  const showJob = Boolean(job) && (finished || (JOB_SHOWN.includes(machine) && job.job_state !== 'COMPLETED'));

  const label = finished ? '已写完' : (FRAMING_LABEL[last.framing_kind] ?? MACHINE_LABEL[machine] ?? machine);
  setText('state', label);
  $('state').classList.toggle('is-danger', FAULTS.includes(machine));
  setText('document', showJob ? (job.document_name ?? '未命名文稿') : '没有正在书写的内容');
  setText('record', showJob ? (job.record ?? '') : '');
  setText('hint', HINT[machine] ?? '');
  document.title = showJob && !finished ? `${Math.floor(job.pct)}% ${label}` : `${label} · 墨迹工坊`;

  $('job').hidden = !showJob;
  if (showJob) {
    const pct = Math.floor(job.pct);
    $('percent-value').textContent = pct;
    $('bar').setAttribute('aria-valuenow', pct);
    $('bar').firstElementChild.style.transform = `scaleX(${job.pct / 100})`;
    $('page').textContent =
      job.page_count === 1 ? `第 ${job.page_number} 页` : `第 ${job.page_number} 页（${job.page_position} / ${job.page_count}）`;
    const eta = machine === 'RUNNING' && job.eta_s !== null;
    $('eta').parentElement.hidden = !eta;
    if (eta) $('eta').textContent = formatEta(job.eta_s);
  }

  const attention = last.attention;
  setText('attention', attention?.message ?? '');
  $('attention').classList.toggle('is-danger', attention?.kind === 'fault');
  if (attention && attention.id !== attentionId) navigator.vibrate?.([200, 100, 200]);
  attentionId = attention?.id ?? null;

  // The E-Stop is never disabled: what this page knows may be out of date.
  $('pause').disabled = pausing || stale || machine !== 'RUNNING' || !job;
}

async function poll() {
  clearTimeout(pollTimer);
  const asked = token;
  try {
    const state = await request('/api/state');
    if (token !== asked) return;
    last = state;
    lastOkAt = Date.now();
  } catch (err) {
    if (token !== asked) return;
    if (err instanceof ApiError && err.status === 401) return forgetPairing();
  }
  render();
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, POLL_MS);
}

async function pause() {
  if (pausing || !last?.job) return;
  pausing = true;
  setText('result', '');
  render();
  try {
    await request('/api/pause', { job_id: last.job.job_id }, PAUSE_TIMEOUT_MS);
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) return forgetPairing();
    setText('result', err instanceof ApiError ? err.message : '没有收到暂停的确认，请看上面的状态，必要时按急停。');
  } finally {
    pausing = false;
  }
  void poll();
}

async function estop() {
  if (stopping) return;
  stopping = true;
  setText('result', '');
  render();
  let message = '急停没有送达！请立即在电脑上急停，或切断写字机电源。';
  for (let i = 0; i < ESTOP_TRIES; i++) {
    try {
      const { machine_state: state } = await request('/api/estop', {});
      message = '';
      if (state === 'ERROR') message = '急停已发出，但写字机没有回应，请立即切断它的电源。';
      if (state === 'DISCONNECTED') message = '写字机没有连接，急停没有作用。如果它还在动，请切断电源。';
      break;
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        stopping = false;
        return forgetPairing();
      }
    }
  }
  stopping = false;
  setText('result', message);
  void poll();
}

function start() {
  $('unpaired').hidden = true;
  $('paired').hidden = false;
  lastOkAt = Date.now();
  render();
  void poll();
}

async function begin() {
  token = storedToken();
  const code = new URLSearchParams(location.hash.slice(1)).get('code');
  if (code) {
    // Used up now; a reload or a shared address must not carry it.
    history.replaceState(null, '', '/');
    showUnpaired('正在配对…', '');
    try {
      token = (await request('/api/pair', { code })).token;
      storedToken(token);
    } catch (err) {
      if (token) return start(); // paired before; the old link does no harm
      const text = err instanceof ApiError ? err.message : '连不上电脑，请确认手机和电脑在同一个局域网，再重新扫码。';
      return showUnpaired('没有配对成功', text);
    }
  }
  if (!token) {
    return showUnpaired('需要扫码配对', '请在电脑上打开「写字机 → 手机查看」，用手机扫描二维码。');
  }
  start();
}

$('pause').addEventListener('click', () => void pause());
$('estop').addEventListener('click', () => void estop());
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && token && !$('paired').hidden) void poll();
});
// The same page opened again with a new code
window.addEventListener('hashchange', () => void begin());
void begin();
