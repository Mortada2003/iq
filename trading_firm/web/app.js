// Dashboard UI: talks to server.py, drives the 3D building, manages JustMarkets / MT5 accounts.
import { Building, FLOORS } from './scene3d.js';

const AR = {
  TrendMaker: 'صانع الترند', MomentumMaker: 'صانع الزخم', ReversalMaker: 'صانع الارتداد',
  BreakoutMaker: 'صانع الكسر', BandMaker: 'صانع البولنجر',
  TrendGuard: 'حارس الترند', VolatilityGuard: 'حارس التذبذب', ChaseGuard: 'حارس المطاردة',
  CostGuard: 'حارس التكلفة', ExhaustionGuard: 'حارس التشبع',
  RiskOfficer: 'مدير المخاطر', SessionManager: 'مدير الأوقات', ExperienceDirector: 'مدير الخبرة',
  CEO: 'المدير التنفيذي',
};
const DESC = {
  TrendMaker: 'يتبع اتجاه السوق: إذا المتوسط السريع (EMA20) فوق البطيء (EMA50) يقترح شراء، والعكس بيع.',
  MomentumMaker: 'يراقب قوة الحركة بمؤشر MACD، ويقترح الدخول ويا الزخم المتصاعد.',
  ReversalMaker: 'يصيد الارتداد: يشتري من التشبع البيعي ويبيع من التشبع الشرائي (RSI).',
  BreakoutMaker: 'يدخل ويا كسر أعلى قمة أو أوطى قاع لآخر 20 شمعة.',
  BandMaker: 'يدخل لما السعر يطلع برا حزام البولنجر ويرجع لداخله.',
  TrendGuard: 'يمنع التداول عكس الترند الكبير (EMA200). حدّه يتعلم: شكد يسمح نعاكس الترند (بالـ ATR).',
  VolatilityGuard: 'يمنع التداول بسوق مجنون (حد يتعلم) أو بسوق ميت (حد ثابت).',
  ChaseGuard: 'يمنع الركض ورا شمعة كبيرة بنفس اتجاه الصفقة.',
  CostGuard: 'يتأكد إن السبريد صغير مقارنة بالستوب.',
  ExhaustionGuard: 'يمنع الشراء بتشبع شرائي والبيع بتشبع بيعي (RSI).',
  RiskOfficer: 'قوانين الفلوس: حد الخسارة اليومي، والتراجع الأقصى، وعدد الصفقات المفتوحة، واستراحة بعد خسائر متتالية. يصغّر اللوت بعد الخسارة ويكبّره ويا الربح.',
  SessionManager: 'يتعلم أي ساعات باليوم تربح وأي ساعات تخسر، ويسكر الساعات الخسرانة.',
  ExperienceDirector: 'يتذكر كل صفقة صارت. إذا الفكرة الجديدة تشبه صفقات خسرت قبل، يرفضها.',
  CEO: 'يوقّع ويفتح الصفقة بس إذا كل اللي تحته وافقوا. يحسب حجم اللوت حتى ما تخسر أكثر من نسبة المخاطرة.',
};
const FLOOR_OF = {};
FLOORS.forEach((f) => f.agents.forEach((a) => { FLOOR_OF[a] = f.key; }));

const $ = (s) => document.querySelector(s);
const nameOf = (n) => AR[n] || n;
const side = (d) => (d > 0 || d === 'BUY' ? 'شراء' : 'بيع');
const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x) ? '—' : Number(x).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }));
const pct = (x) => `${Math.round((x || 0) * 100)}%`;
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let state = null;
let seq = 0;
let selected = null;
let firstLoad = true;

// If this device can't draw 3D, everything else keeps working without the building.
let building;
try {
  building = new Building($('#scene'), { onSelect: selectAgent, nameOf });
} catch (e) {
  const noop = () => {};
  building = { setLabel: noop, select: noop, scan: noop, lesson: noop, decision: (p, cb) => { cb('start', p); cb('end', p); } };
  $('#scene').innerHTML = '<div class="no3d">جهازك أو المتصفح ما يدعم الرسم 3D، بس الشركة شغالة وكل شي يبين بالقوائم.</div>';
}

// ------------------------------------------------------------ api
// On the PC, server.py answers /api/*. Anywhere else (phone app, no server) the firm runs inside the page.
let local = null;
async function detectMode() {
  try {
    const r = await fetch('api/state', { cache: 'no-store' });
    if (r.ok && (r.headers.get('content-type') || '').includes('json') && (await r.json()).engine) return;
  } catch { /* no server here */ }
  const { LocalEngine } = await import('./local-engine.js');
  local = new LocalEngine();
  document.body.classList.add('local');
}

async function api(method, path, body) {
  if (local) return local.handle(method, path, body);
  const res = await fetch(`api/${path}`, {
    method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(msg, error = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = `toast show${error ? ' error' : ''}`;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.className = 'toast'; }, 4000);
}

// ------------------------------------------------------------ polling
async function poll() {
  try {
    const s = await api('GET', `state?since=${firstLoad ? 0 : seq}`);
    if (s.seq < seq) seq = 0; // server restarted
    const evs = s.events;
    state = s;
    renderTop();
    renderFloors();
    renderProgress();
    updateLabels();
    for (const e of evs) handleEvent(e, firstLoad);
    seq = s.seq;
    firstLoad = false;
  } catch (e) {
    setStatus('error', local ? `خطأ: ${e.message}` : 'السيرفر مو شغال. شغّل: python server.py');
  }
  setTimeout(poll, local ? 400 : 700);
}

// ------------------------------------------------------------ top bar
const STATUS_AR = { stopped: 'متوقف', connecting: 'جاري الاتصال', running: 'شغالة', error: 'خطأ' };
const MODE_AR = { demo: 'ديمو', real: 'حقيقي', simulation: 'محاكاة' };

function setStatus(st, msg) {
  $('#status-pill').className = `pill ${st}`;
  $('#status-text').textContent = STATUS_AR[st] || st;
  const m = $('#message');
  m.textContent = msg || '';
  m.className = `message${st === 'error' ? ' error' : ''}`;
}

function renderTop() {
  const { engine, account, positions } = state;
  setStatus(engine.status, engine.message);
  const a = account || {};
  $('#acc-name').textContent = a.name || (a.login ? `#${a.login}` : '—');
  const mode = $('#acc-mode');
  mode.textContent = MODE_AR[a.mode] || '';
  mode.className = `badge ${a.mode || ''}`;
  const cur = a.currency ? ` ${a.currency}` : '';
  $('#acc-balance').textContent = a.balance !== undefined ? fmt(a.balance) + cur : '—';
  $('#acc-equity').textContent = a.equity !== undefined ? fmt(a.equity) + cur : '—';
  $('#acc-open').textContent = (positions || []).length;
  const busy = engine.status === 'running' || engine.status === 'connecting';
  $('#btn-sim').disabled = busy;
  $('#btn-stop').disabled = !busy;
}

// ------------------------------------------------------------ events -> feed + 3D
function feedItem(cls, time, head, detail) {
  const feed = $('#feed');
  feed.querySelector('.empty')?.remove();
  const el = document.createElement('div');
  el.className = `item ${cls}`;
  el.innerHTML = `<div class="t">${esc(time || '')}</div><div class="h">${head}</div>${detail ? `<div class="d">${detail}</div>` : ''}`;
  feed.prepend(el);
  while (feed.children.length > 150) feed.lastChild.remove();
}

function opinionChips(ops) {
  return ops.map((o) => `<span class="chip ${o.approve ? 'ok' : 'no'}" title="${esc(o.reason)}">${o.approve ? '✓' : '✗'} ${nameOf(o.agent)}</span>`).join('');
}

function handleEvent(e, quiet) {
  const d = e.data;
  if (e.kind === 'system') {
    feedItem(`system ${d.level}`, new Date(e.at * 1000).toLocaleTimeString(), `ℹ️ ${esc(d.msg)}`);
    if (!quiet && d.level === 'error') toast(d.msg, true);
    return;
  }
  if (e.kind === 'scan') { if (!quiet) building.scan(d.votes); return; }
  if (e.kind === 'decision') {
    const blockers = [...d.reviews, ...d.leaders].filter((o) => !o.approve);
    const makers = d.votes.filter((v) => v.direction === d.direction).map((v) => nameOf(v.agent)).join('، ');
    if (d.approved) {
      feedItem('approved', d.time, `✅ <b>${side(d.direction)} ${esc(d.symbol)}</b> — وقّع المدير: ${d.volume} لوت`,
        `اقترحها: ${esc(makers)}<br>${opinionChips([...d.reviews, ...d.leaders])}<br>
         <span class="en">entry ${fmt(d.entry, 5)} · SL ${fmt(d.sl, 5)} · TP ${fmt(d.tp, 5)} · risk ${fmt(d.risk_money)}</span>`);
    } else if ($('#f-rejected').checked) {
      feedItem('rejected', d.time, `⛔ ${side(d.direction)} ${esc(d.symbol)} — رفضها ${blockers.map((o) => nameOf(o.agent)).join('، ') || 'المدير'}`,
        `اقترحها: ${esc(makers)}<br>${blockers.map((o) => `<span class="en">${esc(o.agent)}: ${esc(o.reason)}</span>`).join('<br>') || `<span class="en">${esc(d.verdict)}</span>`}`);
    }
    if (!quiet) building.decision(d, onStage);
    return;
  }
  if (e.kind === 'lesson') {
    const real = d.kind === 'REAL';
    const win = d.r > 0;
    const changes = d.changes.map((c) => `<span class="chip learn" title="${esc(c.text)}">${nameOf(c.agent)}</span>`).join('')
      || '<span class="chip">ما تغيّر شي</span>';
    const raw = d.changes.map((c) => `<span class="en">${esc(c.text)}</span>`).join('<br>');
    if (real) {
      feedItem('lesson', d.time, `📘 درس من صفقة ${esc(d.symbol)}: <b class="${win ? 'good' : 'bad'}">${win ? 'ربح' : 'خسارة'} ${d.r > 0 ? '+' : ''}${fmt(d.r)}R</b>${d.profit !== '' ? ` (${fmt(d.profit)})` : ''}`,
        `تعلّم: ${changes}<br>${raw}`);
    } else if ($('#f-shadow').checked) {
      feedItem('shadow', d.time, `👻 فكرة مرفوضة (${side(d.side)} ${esc(d.symbol)}) جانت راح <b class="${win ? 'good' : 'bad'}">${win ? 'تربح' : 'تخسر'} ${fmt(d.r)}R</b>`,
        `تعلّم: ${changes}`);
    }
    if (!quiet) building.lesson(d);
  }
}

function onStage(key, val) {
  const pipe = $('#pipeline');
  if (key === 'start') {
    pipe.classList.remove('hidden');
    pipe.querySelectorAll('.stage').forEach((s) => { s.className = 'stage'; });
    $('#pipe-title').textContent = `💡 فكرة ${side(val.direction)} ${val.symbol}`;
    return;
  }
  if (key === 'end') {
    clearTimeout(onStage.t);
    onStage.t = setTimeout(() => pipe.classList.add('hidden'), 2500);
    return;
  }
  const st = pipe.querySelector(`[data-floor="${key}"]`);
  if (st) st.className = `stage ${val}`;
}

// ------------------------------------------------------------ floors tab
function agentData(name) {
  if (!state) return null;
  if (name === 'CEO') return { name, ceo: state.ceo };
  for (const k of ['makers', 'reviewers', 'leadership']) {
    const a = state.floors[k].find((x) => x.name === name);
    if (a) return a;
  }
  return null;
}

function metricText(a) {
  if (!a) return '';
  if (a.ceo) return `${a.ceo.approved}/${a.ceo.proposals} ✍️`;
  if (a.trust) return Object.entries(a.trust).map(([s, w]) => `×${fmt(w)}`).join(' ');
  if (a.limits) return Object.values(a.limits).map((v) => fmt(v)).join(' ');
  if (a.size !== undefined) return `size ×${fmt(a.size)}`;
  if (a.memory) return `🧠 ${Object.values(a.memory).reduce((x, y) => x + y, 0)}`;
  if (a.blocked_hours) return `⛔ ${Object.values(a.blocked_hours).reduce((x, y) => x + y.length, 0)}h`;
  return '';
}

function updateLabels() {
  for (const f of FLOORS) for (const n of f.agents) building.setLabel(n, metricText(agentData(n)));
}

let floorsKey = '';
function renderFloors() {
  const key = JSON.stringify([state.floors, state.ceo, selected]);
  if (key === floorsKey) return;
  floorsKey = key;
  const html = [...FLOORS].reverse().map((f) => `
    <div class="floor-block"><h4>${f.label} · ${f.ar}</h4>
      ${f.agents.map((n) => {
        const a = agentData(n) || {};
        const graded = (a.right || 0) + (a.wrong || 0);
        return `<div class="agent-row ${n === selected ? 'sel' : ''}" data-agent="${n}">
          <span>${nameOf(n)} <small style="color:var(--muted)">${n}</small></span><span class="m">${esc(metricText(a))}</span>
          ${a.ceo ? '' : `<div class="bar" title="الدقة ${pct(a.accuracy)} من ${graded}"><div style="width:${pct(a.accuracy)}"></div></div>`}
        </div>`;
      }).join('')}
    </div>`).join('');
  $('#floors').innerHTML = html;
  $('#floors').querySelectorAll('.agent-row').forEach((r) => r.addEventListener('click', () => selectAgent(r.dataset.agent)));
  renderAgentCard();
}

function renderAgentCard() {
  const card = $('#agent-card');
  if (!selected) { card.classList.add('hidden'); return; }
  const a = agentData(selected) || {};
  const rows = [];
  const graded = (a.right || 0) + (a.wrong || 0);
  if (!a.ceo) rows.push(['قراراته المقيّمة', graded], ['الدقة', pct(a.accuracy)]);
  if (a.trust) Object.entries(a.trust).forEach(([s, w]) => rows.push([`الثقة بيه (${s})`, `×${fmt(w)}`]));
  if (a.limits) {
    Object.entries(a.limits).forEach(([s, v]) => rows.push([`الحد (${s})`, fmt(v)]));
    rows.push(['الحد بالبداية', fmt(a.start)], ['المدى المسموح', `${fmt(a.min)} … ${fmt(a.max)}`]);
  }
  if (a.size !== undefined) rows.push(['حجم الصفقة الحالي', `×${fmt(a.size)}`], ['خسائر متتالية', a.losing_streak], ['استراحة لحد', a.pause_until || '—']);
  if (a.blocked_hours) Object.entries(a.blocked_hours).forEach(([s, h]) => rows.push([`ساعات مسكّرة (${s})`, h.length ? h.join(', ') : 'ولا ساعة']));
  if (a.memory) {
    Object.entries(a.memory).forEach(([s, n]) => rows.push([`الذاكرة (${s})`, `${n} صفقة`]));
    rows.push(['يبدي يحكم بعد', `${a.memory_needed} صفقة`]);
  }
  if (a.ceo) rows.push(['أفكار وصلت لمكتبه', a.ceo.proposals], ['وقّع عليها', a.ceo.approved], ['رفضها الفريق', a.ceo.rejected]);
  card.innerHTML = `<div class="big">🤖 ${nameOf(selected)} <small style="color:var(--muted)">${selected}</small></div>
    <div class="hint">${DESC[selected] || ''}</div>
    <div class="kv">${rows.map(([k, v]) => `<span>${k}</span><span>${esc(v)}</span>`).join('')}</div>`;
  card.classList.remove('hidden');
}

function selectAgent(name) {
  selected = name;
  building.select(name);
  showTab('floors');
  floorsKey = '';
  if (state) renderFloors();
}

// ------------------------------------------------------------ progress tab
function renderProgress() {
  const g = state.graduation;
  const demo = state.track.demo || { trades: 0 };
  const p = Math.min(1, demo.trades / g.need.min_trades);
  $('#grad').innerHTML = `<h3>🎓 امتحان التخرج للأموال الحقيقية: ${g.ok ? '<span class="good">نجح ✅</span>' : '<span class="warn">بعد ما نجح</span>'}</h3>
    <div class="progress"><div style="width:${Math.round(p * 100)}%"></div></div>
    <div class="checks">${g.checks.map((c) => `<div>${c.ok ? '✅' : '⬜'} <span dir="ltr">${esc(c.text)}</span></div>`).join('')}</div>
    <p class="hint">صفقات <b>الديمو</b> بس تنحسب بالامتحان. حتى لو نجح، لازم أنت بنفسك تحط <code>"allow_real_money": true</code> بملف config.json.
    ${state.engine.allow_real_money ? '<br><span class="warn">⚠️ allow_real_money مفعّل حالياً.</span>' : ''}</p>`;
  const tr = Object.entries(state.track);
  $('#track').innerHTML = tr.length ? `<table><tr><th>الحساب</th><th>صفقات</th><th>فوز</th><th>PF</th><th>صافي</th><th>تراجع</th></tr>
    ${tr.map(([m, s]) => `<tr><td>${MODE_AR[m] || m}</td><td class="num">${s.trades}</td><td class="num">${pct(s.win_rate)}</td>
      <td class="num">${s.profit_factor === null ? '∞' : fmt(s.profit_factor)}</td><td class="num">${fmt(s.net_r, 1)}R</td><td class="num">${fmt(s.max_dd_r, 1)}R</td></tr>`).join('')}</table>`
    : '<div class="empty">بعد ماكو صفقات مسكّرة.</div>';
  const pos = state.positions || [];
  $('#positions').innerHTML = pos.length ? `<table><tr><th>الرمز</th><th>الاتجاه</th><th>لوت</th><th>دخول</th><th>ربح</th></tr>
    ${pos.map((q) => `<tr><td>${esc(q.symbol)}</td><td>${side(q.side)}</td><td class="num">${q.volume}</td><td class="num">${fmt(q.entry, 5)}</td>
      <td class="num ${q.profit >= 0 ? 'good' : 'bad'}">${fmt(q.profit)}</td></tr>`).join('')}</table>`
    : '<div class="empty">ماكو صفقات مفتوحة.</div>';
}

// ------------------------------------------------------------ accounts tab
async function loadAccounts() {
  const { accounts } = await api('GET', 'accounts');
  const box = $('#acc-list');
  if (!accounts.length) {
    box.innerHTML = '<div class="card empty">بعد ما ضفت حساب. ابدِ بحساب <b>ديمو</b> حتى تتدرب الشركة بأموال وهمية.</div>';
    return;
  }
  box.innerHTML = accounts.map((a) => `
    <div class="card acc" data-id="${a.id}">
      <div class="top"><b>${esc(a.name)}</b><span class="badge ${a.kind}">${MODE_AR[a.kind]}</span></div>
      <div class="sub">${esc(a.broker)} · #${esc(a.login)} @ ${esc(a.server)}${a.has_password ? '' : ' · (بدون كلمة سر)'}</div>
      <div class="btns">
        <button class="btn small" data-act="test">🔌 اختبار</button>
        <button class="btn small ok" data-act="start">▶ تشغيل الشركة</button>
        <button class="btn small ghost" data-act="edit">✏️ تعديل</button>
        <button class="btn small ghost" data-act="del">🗑 حذف</button>
      </div>
      <div class="result"></div>
    </div>`).join('');
  box.querySelectorAll('button[data-act]').forEach((b) => b.addEventListener('click', () => accountAction(b, accounts)));
}

async function accountAction(btn, accounts) {
  const card = btn.closest('.acc');
  const id = card.dataset.id;
  const acc = accounts.find((a) => a.id === id);
  const out = card.querySelector('.result');
  const act = btn.dataset.act;
  try {
    if (act === 'test') {
      out.innerHTML = '⏳ جاري الاتصال بـ MT5...';
      const { result: r } = await api('POST', `accounts/${id}/test`);
      out.innerHTML = `<div class="good">✅ تم الاتصال: ${esc(r.server)} · ${MODE_AR[r.mode]}</div>
        <div>الرصيد: <b dir="ltr">${fmt(r.balance)} ${esc(r.currency)}</b> · الرافعة 1:${r.leverage}</div>
        ${r.kind_matches ? '' : `<div class="bad">⚠️ سجلته كـ ${MODE_AR[acc.kind]} بس هو حساب ${MODE_AR[r.mode]}! صحح النوع.</div>`}
        ${r.missing_symbols.length ? `<div class="warn">⚠️ هاي الرموز ما موجودة بهذا الحساب: <span dir="ltr">${esc(r.missing_symbols.join(', '))}</span>. غيّر "symbols" بملف config.json لنفس الأسماء اللي بـ Market Watch.</div>` : ''}`;
    } else if (act === 'start') {
      if (acc.kind === 'real' && !confirm('⚠️ هذا حساب حقيقي بفلوس حقيقية.\nالشركة راح تتأكد إنها نجحت بامتحان الديمو قبل ما تتداول.\nمتأكد تريد تكمل؟')) return;
      await api('POST', `accounts/${id}/start`);
      toast(`جاري تشغيل الشركة على ${acc.name}...`);
      showTab('live');
    } else if (act === 'edit') {
      const f = $('#acc-form');
      ['id', 'name', 'broker', 'kind', 'login', 'server', 'path'].forEach((k) => { f.elements[k].value = acc[k] || ''; });
      f.elements.password.value = '';
      f.elements.password.placeholder = 'اتركها فارغة حتى تبقى كلمة السر القديمة';
      $('#form-title').textContent = `✏️ تعديل ${acc.name}`;
      f.scrollIntoView({ behavior: 'smooth' });
    } else if (act === 'del') {
      if (!confirm(`تحذف الحساب "${acc.name}" من هذا الجهاز؟`)) return;
      await api('DELETE', `accounts/${id}`);
      loadAccounts();
    }
  } catch (e) {
    out.innerHTML = `<div class="bad">❌ ${esc(e.message)}</div>`;
  }
}

function resetForm() {
  const f = $('#acc-form');
  f.reset();
  f.elements.id.value = '';
  f.elements.password.placeholder = 'كلمة سر التداول (Master password)';
  $('#form-title').textContent = '➕ إضافة حساب JustMarkets / MT5';
  $('#form-error').textContent = '';
}

$('#acc-form').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const data = Object.fromEntries(new FormData(f).entries());
  try {
    if (data.id) await api('PUT', `accounts/${data.id}`, data);
    else await api('POST', 'accounts', data);
    toast('✅ انحفظ الحساب');
    resetForm();
    loadAccounts();
  } catch (e) {
    $('#form-error').textContent = e.message;
  }
});
$('#form-cancel').addEventListener('click', resetForm);

// ------------------------------------------------------------ controls
function showTab(name) {
  document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.id === `tab-${name}`));
}
document.querySelectorAll('.tabs button').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));
$('#btn-panel').addEventListener('click', () => document.body.classList.toggle('sheet-open'));

$('#btn-sim').addEventListener('click', async () => {
  try {
    await api('POST', 'simulation/start', { speed: Number($('#sim-speed').value), fresh: $('#sim-fresh').checked });
    toast('▶ بدت المحاكاة: سوق وهمي، والمخ منفصل عن مخ حسابك');
  } catch (e) { toast(e.message, true); }
});
$('#btn-stop').addEventListener('click', async () => {
  try { await api('POST', 'stop'); toast('⏹ جاري الإيقاف...'); } catch (e) { toast(e.message, true); }
});

function localAccountsTab() {
  $('#acc-form').classList.add('hidden');
  $('#acc-list').innerHTML = `<div class="card">
    <h3>📱 هذا تطبيق الموبايل</h3>
    <p class="hint">بالموبايل الشركة تشتغل على <b>سوق محاكاة</b> وتتعلم، واللي تتعلمه ينحفظ بهذا الجهاز.</p>
    <p class="hint">ربط حساب <b>JustMarkets / MT5</b> والتداول بالديمو أو الحقيقي يصير من <b>برنامج الكمبيوتر</b>،
    لأن MetaTrader 5 يسمح للروبوتات تتداول بس من ويندوز:</p>
    <ol class="hint">
      <li>نزّل البرنامج على الكمبيوتر وشغّل <code>START.bat</code>.</li>
      <li>من تبويب الحسابات هناك ضيف حسابك، واختبره، وشغّل الشركة.</li>
    </ol>
    <a class="btn primary" href="https://github.com/Mortada2003/iq/tree/ccr-f96d9c25-oo9ndt/trading_firm">⬇️ برنامج الكمبيوتر على GitHub</a>
  </div>`;
}

(async () => {
  await detectMode();
  if (local) {
    localAccountsTab();
    $('#sim-speed').value = '3';
    try { await api('POST', 'simulation/start', { speed: 3, fresh: false }); } catch { /* already running */ }
  } else {
    loadAccounts().catch(() => {});
  }
  if (window.matchMedia('(max-width: 900px)').matches) document.body.classList.add('sheet-open');
  // keep the building below the header bar on phones
  const fitTop = () => document.documentElement.style.setProperty('--top', `${$('.topbar').getBoundingClientRect().bottom + 4}px`);
  new ResizeObserver(fitTop).observe($('.topbar'));
  poll();
})();
