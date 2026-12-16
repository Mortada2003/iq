// Dashboard UI: talks to server.py, drives the 3D building, manages JustMarkets / MT5 accounts.
import { Building, FLOORS } from './scene3d.js';

const AR = {
  TrendMaker: 'صانع الترند', MomentumMaker: 'صانع الزخم', ReversalMaker: 'صانع الارتداد',
  BreakoutMaker: 'صانع الكسر', BandMaker: 'صانع البولنجر',
  TrendGuard: 'حارس الترند', VolatilityGuard: 'حارس التذبذب', ChaseGuard: 'حارس المطاردة',
  CostGuard: 'حارس التكلفة', ExhaustionGuard: 'حارس التشبع',
  RiskOfficer: 'مدير المخاطر', SessionManager: 'مدير الأوقات', ExperienceDirector: 'مدير الخبرة',
  MistakeKeeper: 'حافظ الأخطاء', CEO: 'المدير التنفيذي',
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
  MistakeKeeper: 'يكتب كل غلطة تكررت كقاعدة مكتوبة («ممنوع: ...») ويرفض أي صفقة تكرر نفس الغلطة. يشيل القاعدة بس إذا الأدلة الجديدة بيّنت إنها مو غلطة.',
  CEO: 'يوقّع ويفتح الصفقة بس إذا كل اللي تحته وافقوا. يحسب حجم اللوت حتى ما تخسر أكثر من نسبة المخاطرة.',
};
const KIND = {
  trade: '📘 صفقة', trust: '⭐ ثقة', limit: '📏 حد', rule: '🚫 قاعدة', avoided: '🛡️ غلطة منعناها',
  hour: '🕐 ساعة', memory: '🧠 ذاكرة',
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
  building = { setLabel: noop, select: noop, scan: noop, lesson: noop, setTheme: noop, xp: noop, levelUp: noop,
    decision: (p, cb) => { cb('start', p); cb('end', p); } };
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
  await local.ready;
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
    renderLevel();
    renderFloors();
    renderProgress();
    updateLabels();
    const quiet = firstLoad || evs.length > 80; // fast training: skip the animations, keep the record
    let shown = 0;
    for (const e of evs) handleEvent(e, quiet || (e.kind === 'knowledge' && ++shown > 6));
    seq = s.seq;
    firstLoad = false;
  } catch (e) {
    setStatus('error', local ? `خطأ: ${e.message}` : 'السيرفر مو شغال. شغّل: python server.py');
  }
  setTimeout(poll, local ? 400 : 700);
}

// ------------------------------------------------------------ top bar
const STATUS_AR = { stopped: 'متوقف', connecting: 'جاري الاتصال', running: 'شغالة', error: 'خطأ' };
const MODE_AR = { demo: 'ديمو', real: 'حقيقي', paper: 'ورقي', history: 'تدريب', simulation: 'محاكاة', backtest: 'اختبار' };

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
  $('#btn-stop').disabled = !busy;
  renderTrainButton();
  // real money: the whole company turns gold so you always know
  const real = !!engine.real;
  document.body.classList.toggle('real-mode', real);
  building.setTheme(real);
  const b = engine.budget;
  $('#real-badge').textContent = b ? `💰 تداول حقيقي · المبلغ ${fmt(b.available)} (${b.profit >= 0 ? '+' : ''}${fmt(b.profit)})` : '💰 تداول حقيقي';
  if (a.progress !== undefined && engine.status === 'running') {
    $('#acc-mode').textContent = `تدريب ${Math.round(a.progress * 100)}%`;
  }
}

// ------------------------------------------------------------ level / knowledge book
function renderLevel() {
  const k = state.knowledge;
  if (!k) return;
  $('#lv-num').textContent = k.level;
  $('#xp-fill').style.width = `${(k.in_level / k.per_level) * 100}%`;
  $('#xp-text').textContent = `${k.in_level}/${k.per_level} XP`;
  $('#level').title = `مجموع الخبرة ${k.xp} XP = ${k.xp} معلومة حقيقية تعلموها. اضغط حتى تشوفها.`;
}

const book = { agent: '', kind: '', items: [], more: false };
async function openBook(agent = book.agent, kind = book.kind, append = false) {
  Object.assign(book, { agent, kind });
  const before = append && book.items.length ? book.items[book.items.length - 1].n : 0;
  const q = `knowledge?limit=150&agent=${encodeURIComponent(agent)}&kind=${encodeURIComponent(kind)}${before ? `&before=${before}` : ''}`;
  let r;
  try { r = await api('GET', q); } catch (e) { toast(e.message, true); return; }
  book.items = append ? [...book.items, ...r.items] : r.items;
  book.more = r.more;
  const total = Object.values(r.counts).reduce((x, y) => x + y, 0);
  const agents = [...new Set(FLOORS.flatMap((f) => f.agents))];
  const html = `<h2>🎖️ مستوى ${r.level} <small dir="ltr">${r.xp} XP</small></h2>
    <div class="xpbar big"><i style="width:${r.xp % 100}%"></i></div>
    <p class="hint">كل معلومة هنا = <b>1 XP</b>، وكل <b>100 XP</b> مستوى جديد. المعلومة تنكتب بس لما مخ الشركة <b>يتغير فعلاً</b>
      بطريقة تأثر على قراراتها الجاية (قاعدة جديدة، حد تحرك، ثقة تغيرت، ساعة انسكرت أو انفتحت، غلطة منعوها، أو صفقة انقفلت وانحفظت).
      تكرار نفس البيانات ما يعطي خبرة.</p>
    <div class="kinds">
      <button class="chip ${kind ? '' : 'on'}" data-kind="">الكل ${total}</button>
      ${Object.entries(KIND).map(([k, t]) => `<button class="chip ${kind === k ? 'on' : ''}" data-kind="${k}">${t} ${r.counts[k] || 0}</button>`).join('')}
    </div>
    <select id="book-agent"><option value="">كل الأعضاء</option>${agents.map((a) => `<option value="${a}" ${a === agent ? 'selected' : ''}>${nameOf(a)}</option>`).join('')}</select>
    <div class="book">${book.items.map((it) => `<div class="entry ${it.kind}">
        <div class="meta"><b>#${it.n}</b> · مستوى ${it.level} · ${KIND[it.kind] || it.kind} · ${esc(nameOf(it.agent))} · ${esc(it.symbol)}
          <span class="src">${esc(it.source)}</span> <span dir="ltr">${esc(String(it.time).slice(0, 16))}</span></div>
        <div class="txt">${esc(it.text)}</div></div>`).join('') || '<div class="empty">بعد ما تعلموا شي هنا. درّبهم وراح تنكتب كل معلومة يتعلمونها.</div>'}
    </div>
    ${book.more ? '<button class="btn ghost" id="book-more">عرض أكثر ⬇</button>' : ''}`;
  openModal(html, 'wide');
  const body = $('#modal-body');
  body.querySelectorAll('[data-kind]').forEach((b) => b.addEventListener('click', () => openBook(book.agent, b.dataset.kind)));
  body.querySelector('#book-agent').addEventListener('change', (e) => openBook(e.target.value, book.kind));
  body.querySelector('#book-more')?.addEventListener('click', () => openBook(book.agent, book.kind, true));
}
$('#level').addEventListener('click', () => openBook('', ''));

// ------------------------------------------------------------ modal (works on the phone app too, no confirm())
function openModal(html, cls = '') {
  $('#modal-body').innerHTML = html;
  $('#modal').className = `modal ${cls}`;
}
function closeModal() { $('#modal').className = 'modal hidden'; }
$('#modal-x').addEventListener('click', closeModal);
$('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });

function ask(html, okText = 'نعم', danger = false) {
  return new Promise((resolve) => {
    openModal(`${html}<div class="row modal-btns"><button class="btn ${danger ? 'danger' : 'primary'}" id="ask-ok">${okText}</button>
      <button class="btn ghost" id="ask-no">إلغاء</button></div>`);
    $('#ask-ok').addEventListener('click', () => { closeModal(); resolve(true); });
    $('#ask-no').addEventListener('click', () => { closeModal(); resolve(false); });
  });
}

function celebrate(level) {
  const el = $('#levelup');
  el.innerHTML = `<div>🎉</div><b>مستوى ${level}</b><small>الشركة صارت أقوى: 100 معلومة حقيقية جديدة</small>`;
  el.className = 'levelup show';
  clearTimeout(celebrate.t);
  celebrate.t = setTimeout(() => { el.className = 'levelup'; }, 3200);
  building.levelUp();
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
  if (e.kind === 'knowledge') {
    feedItem(`knowledge ${d.kind}`, d.time, `🧠 <b>+1 XP</b> · ${KIND[d.kind] || ''} · ${esc(nameOf(d.agent))}`, esc(d.text));
    if (!quiet) building.xp(d.agent);
    return;
  }
  if (e.kind === 'levelup') {
    feedItem('levelup', '', `🎉 <b>وصلوا مستوى ${d.level}</b> (${d.xp} XP)`);
    if (!firstLoad) celebrate(d.level);
    return;
  }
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
  if (a.rules_total !== undefined) return `🚫 ${a.rules_total}`;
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
  if (a.rules_total !== undefined) rows.push(['قواعد مكتوبة («ممنوع»)', a.rules_total], ['أنواع صفقات يعرفها', a.setups_known]);
  const rules = (a.rules || []).map((r) => `<li>🚫 ${esc(r.text)} <small>(${r.losses} خسارة من ${r.n}، منعها ${r.avoided} مرة)</small></li>`).join('');
  card.innerHTML = `<div class="big">🤖 ${nameOf(selected)} <small style="color:var(--muted)">${selected}</small></div>
    <div class="hint">${DESC[selected] || ''}</div>
    <div class="kv">${rows.map(([k, v]) => `<span>${k}</span><span>${esc(v)}</span>`).join('')}</div>
    ${rules ? `<h4>القواعد اللي كتبها</h4><ul class="rules">${rules}</ul>` : ''}
    <h4>آخر شي تعلّمه <button class="btn small ghost" id="agent-book">📖 كل اللي تعلّمه</button></h4>
    <div class="learned" id="agent-learned">${learnedCache[selected] ?? '⏳'}</div>`;
  card.querySelector('#agent-book').addEventListener('click', () => openBook(selected, ''));
  card.classList.remove('hidden');
}

const learnedCache = {};
async function loadLearned(name) {
  try {
    const r = await api('GET', `knowledge?limit=4&agent=${name}`);
    learnedCache[name] = r.items.map((it) => `<div class="entry"><div class="meta">#${it.n} · ${KIND[it.kind] || ''} · ${esc(it.source)}</div>
      <div class="txt">${esc(it.text)}</div></div>`).join('') || '<div class="empty">بعده ما تعلّم شي يغيّر قراراته.</div>';
  } catch { learnedCache[name] = ''; }
  if (selected === name) { const el = $('#agent-learned'); if (el) el.innerHTML = learnedCache[name]; }
}

function selectAgent(name) {
  selected = name;
  loadLearned(name);
  building.select(name);
  showTab('floors');
  floorsKey = '';
  if (state) renderFloors();
}

// ------------------------------------------------------------ progress tab
function renderProgress() {
  const g = state.graduation;
  const fwd = (state.track.demo?.trades || 0) + (state.track.paper?.trades || 0);
  const p = Math.min(1, fwd / g.need.min_trades);
  $('#grad').innerHTML = `<h3>🎓 امتحان التخرج للأموال الحقيقية: ${g.ok ? '<span class="good">نجح ✅</span>' : '<span class="warn">بعد ما نجح</span>'}</h3>
    <div class="progress"><div style="width:${Math.round(p * 100)}%"></div></div>
    <div class="checks">${g.checks.map((c) => `<div>${c.ok ? '✅' : '⬜'} <span dir="ltr">${esc(c.text)}</span></div>`).join('')}</div>
    <p class="hint">تنحسب بالامتحان صفقات <b>الديمو</b> و<b>الورقي</b> (السوق المباشر بأموال وهمية). التدريب على تاريخ السوق يقوّي الذاكرة
    ويرفع المستوى بس ما ينحسب بالامتحان. وحتى لو نجح، الشركة ما تلمس فلوس حقيقية إلا لما <b>أنت</b> تعطيها إذن ومبلغ من تبويب الحسابات.</p>`;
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
    <div class="card acc ${a.real_allowed ? 'allowed' : ''}" data-id="${a.id}">
      <div class="top"><b>${esc(a.name)}</b><span class="badge ${a.kind}">${MODE_AR[a.kind]}</span></div>
      <div class="sub">${esc(a.broker)} · #${esc(a.login)} @ ${esc(a.server)}${a.platform === 'metaapi' ? ` · ☁️ MetaApi (${esc(a.region)})` : (a.has_password ? '' : ' · (بدون كلمة سر)')}</div>
      <div class="btns">
        <button class="btn small" data-act="test">🔌 اختبار</button>
        ${a.kind === 'demo' ? '<button class="btn small ok" data-act="start">▶ تشغيل ديمو</button>' : ''}
        <button class="btn small" data-act="paper" title="السوق المباشر من حسابك، بس الصفقات وهمية وما توصل للوسيط">📄 ورقي</button>
        <button class="btn small" data-act="history" title="يتدربون على تاريخ أسعار هذا الحساب بالرصيد الوهمي">🎓 تدريب على تاريخه</button>
        <button class="btn small ghost" data-act="edit">✏️ تعديل</button>
        <button class="btn small ghost" data-act="del">🗑 حذف</button>
      </div>
      ${a.kind === 'real' ? (a.real_allowed ? `
        <div class="perm on">✅ مسموح للشركة تتداول بـ <b dir="ltr">${fmt(a.capital)}</b> من ${esc(a.granted_at)}
          ${a.accept_unready ? '<br><span class="warn">⚠️ عطيت الإذن قبل ما تنجح بالامتحان.</span>' : ''}</div>
        <div class="btns"><button class="btn small gold" data-act="real-start">💰 دز تداول بأموال حقيقية</button>
          <button class="btn small danger" data-act="revoke">🚫 سحب الإذن</button></div>`
        : `<div class="perm">🔒 الشركة ما تكدر تتداول بفلوس هذا الحساب إلا من تعطيها إذن.</div>
        <div class="btns"><button class="btn small gold" data-act="grant">💰 إذن التداول بأموال حقيقية</button></div>`) : ''}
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
        ${Object.entries(r.names || {}).some(([k, v]) => k !== v) ? `<div class="hint">🔎 أسماء الرموز بهذا الحساب: <span dir="ltr">${esc(Object.entries(r.names).filter(([k, v]) => k !== v).map(([k, v]) => k + ' → ' + v).join(', '))}</span> (الشركة تستعملها تلقائياً)</div>` : ''}
        ${r.missing_symbols.length ? `<div class="warn">⚠️ هاي الرموز ما موجودة بهذا الحساب: <span dir="ltr">${esc(r.missing_symbols.join(', '))}</span>. غيّر "symbols" بملف config.json لنفس الأسماء اللي بـ Market Watch.</div>` : ''}`;
    } else if (act === 'start') {
      await api('POST', `accounts/${id}/start`);
      toast(`جاري تشغيل الشركة على ${acc.name}...`);
      showTab('live');
    } else if (act === 'paper') {
      const bal = trainBalance();
      if (!(await ask(`<h3>📄 تداول ورقي على ${esc(acc.name)}</h3><p>الشركة تاخذ الأسعار <b>المباشرة</b> من حسابك بـ MT5 وتتداول بنفس الخوارزمية بالضبط،
        بس برصيد <b>وهمي ${fmt(bal)}</b> (تغيّره من «رصيد التدريب» فوق). ولا صفقة توصل للوسيط.</p>`, '📄 ابدأ'))) return;
      await api('POST', `accounts/${id}/paper`, { balance: bal });
      localStorage.setItem('live-account', id);
      toast('📄 بدا التداول الورقي على السوق المباشر');
      showTab('live');
    } else if (act === 'history') {
      await api('POST', 'training/start', { account: id, balance: trainBalance(), speed: Number($('#train-speed').value) });
      toast(`🎓 تدريب على تاريخ أسعار ${acc.name} برصيد وهمي ${fmt(trainBalance())}`);
      showTab('live');
    } else if (act === 'grant') {
      await grantReal(acc);
    } else if (act === 'real-start') {
      if (!(await ask(`<h3>💰 تداول بأموال حقيقية</h3><p>الشركة راح تفتح صفقات <b>حقيقية</b> على ${esc(acc.name)}
        بحدود المبلغ اللي عطيتها: <b dir="ltr">${fmt(acc.capital)}</b> (+ أرباحها أو − خسائرها منه).</p>
        <p>كل الشركة راح يصير لونها <b style="color:#facc15">ذهبي</b> طول ما هي تتداول بفلوس حقيقية.</p>`, '💰 ابدأ التداول الحقيقي', true))) return;
      await api('POST', `accounts/${id}/start`);
      toast('💰 جاري التشغيل بأموال حقيقية...');
      showTab('live');
    } else if (act === 'revoke') {
      await api('DELETE', `accounts/${id}/real`);
      toast('🚫 انسحب الإذن. الشركة ما تكدر تتداول بفلوس هذا الحساب.');
      loadAccounts();
    } else if (act === 'edit') {
      const f = $('#acc-form');
      ['id', 'name', 'broker', 'kind', 'login', 'server', 'path', 'metaapi_id'].forEach((k) => { f.elements[k].value = acc[k] || ''; });
      f.elements.platform.value = acc.platform || 'mt5';
      f.elements.region.value = acc.region || 'new-york';
      f.elements.password.value = '';
      f.elements.password.placeholder = 'اتركها فارغة حتى تبقى كلمة السر القديمة';
      f.elements.token.value = '';
      f.elements.token.placeholder = acc.has_token ? 'اتركه فارغ حتى يبقى التوكن القديم' : 'يبقى بس بهذا الجهاز';
      platformFields();
      $('#form-title').textContent = `✏️ تعديل ${acc.name}`;
      f.scrollIntoView({ behavior: 'smooth' });
    } else if (act === 'del') {
      if (!(await ask(`<p>تحذف الحساب «${esc(acc.name)}» من هذا الجهاز؟</p>`, '🗑 حذف', true))) return;
      await api('DELETE', `accounts/${id}`);
      loadAccounts();
    }
  } catch (e) {
    out.innerHTML = `<div class="bad">❌ ${esc(e.message)}</div>`;
  }
}

// One switch: 🎓 training (real past prices) ⇄ 📡 live (the live market from MT5), both with the amount you set.
// The lit side is what runs now. Tapping the other side switches; after a new amount, the lit side restarts with it.
// It never stops trading on an account (demo or real money): only the stop button does that.
function modeState() {
  const e = state?.engine || {};
  const busy = e.status === 'running' || e.status === 'connecting';
  const now = !busy ? '' : e.mode === 'history' ? 'train' : e.mode === 'paper' ? 'live' : 'account';
  const changed = (now === 'train' || now === 'live') && e.train_balance != null && Number(e.train_balance) !== trainBalance();
  return { busy, now, changed };
}

function renderTrainButton() {
  const { now, changed } = modeState();
  for (const [id, m, label] of [['#btn-train', 'train', '🎓 تدريب'], ['#btn-live', 'live', '📡 حي']]) {
    const btn = $(id), on = now === m;
    btn.classList.toggle('on', on);
    btn.classList.toggle('change', on && changed);
    btn.textContent = on && changed ? `🔁 ابدأ بـ ${Math.round(trainBalance()).toLocaleString('en-US')}` : label;
    btn.disabled = now === 'account' || (on && !changed);
  }
}

async function liveAccount() {
  const { accounts } = await api('GET', 'accounts');
  const saved = localStorage.getItem('live-account');
  return accounts.find((a) => a.id === saved) || accounts.find((a) => a.kind === 'demo') || accounts[0];
}

// Live trading from an Android phone: Termux runs the firm, MetaApi runs MT5 in the cloud (no PC, no VPS)
const TERMUX_CMD = 'curl -fsSL https://raw.githubusercontent.com/Mortada2003/iq/ccr-f96d9c25-oo9ndt/trading_firm/setup_termux.sh | bash';
const ANDROID_STEPS = `
  <h4>📱 تداول آلي من موبايل أندرويد (بدون كمبيوتر)</h4>
  <ol class="hint">
    <li>بموقع <a href="https://app.metaapi.cloud" target="_blank" rel="noopener">app.metaapi.cloud</a> سجّل وضيف حسابك JustMarkets (MT5): رقم الحساب وكلمة السر والسيرفر. هم يشغّلون MT5 بسيرفراتهم. انتظر لحد ما يصير <b>Deployed</b>، وانسخ الـ Account ID والمنطقة، والـ API token من صفحة API access.</li>
    <li>نزّل تطبيق <b>Termux</b> من F-Droid، وافتحه والصق هذا السطر:
      <div class="cmd"><code dir="ltr">${TERMUX_CMD}</code><button class="btn small" type="button" data-copy="${TERMUX_CMD}">📋 نسخ</button></div></li>
    <li>اكتب <code>firm</code>. تنفتح اللوحة بمتصفح الموبايل. من الحسابات ضيف حسابك واختار «MT5 سحابي عن طريق MetaApi»، وابدي بالديمو.</li>
    <li>خلي الموبايل على الشاحن والواي فاي، وطفّي «تحسين البطارية» لـ Termux من إعدادات أندرويد.</li>
  </ol>
  <p class="hint">MetaApi خدمة خارجية وممكن تكون مدفوعة. شوف أسعارها بموقعهم قبل ما تبدي.</p>`;
document.addEventListener('click', async (ev) => {
  const b = ev.target.closest('[data-copy]');
  if (!b) return;
  try { await navigator.clipboard.writeText(b.dataset.copy); toast('📋 انسخ. الصقه بـ Termux'); }
  catch { toast('ما كدرت أنسخ. اضغط على السطر مطولاً وانسخه', true); }
});

async function startMode(m) {
  if (m === 'live' && local) {
    openModal(`<h3>📡 الوضع الحي</h3>
      <p>الحي يعني الشركة تشتغل على أسعار السوق <b>هسه</b>، وهاي الأسعار تجي من <b>MetaTrader 5</b> وحسابك بـ JustMarkets.</p>
      <p>هاي الصفحة داخل تطبيق Claude ممنوعة تتصل بأي موقع برّه، فما تكدر توصل لـ MT5 بنفسها. بس تكدر تشغّل نفس الشركة <b>على موبايلك</b> بالطريقة هاي:</p>
      ${ANDROID_STEPS}
      <p class="hint">أو من كمبيوتر ويندوز أو VPS بسطر واحد (قسم «بدون لابتوب» بملف README).</p>`);
    return;
  }
  let acc = null;
  if (m === 'live') {
    acc = await liveAccount();
    if (!acc) { showTab('accounts'); throw new Error('ضيف حسابك (JustMarkets / MT5) أول من تبويب الحسابات، وبعدين اضغط 📡 حي.'); }
  }
  const { now } = modeState();
  if (now === 'train' || now === 'live') await api('POST', 'stop');
  if (m === 'train') await api('POST', 'training/start', { balance: trainBalance(), speed: Number($('#train-speed').value) });
  else await api('POST', `accounts/${acc.id}/paper`, { balance: trainBalance() });
  const s = await api('GET', 'state?since=0');
  if (s.engine.status === 'stopped' || s.engine.status === 'error') throw new Error(s.engine.message);
  toast(m === 'train' ? `🎓 بدا التدريب على أسعار السوق الحقيقية برصيد وهمي ${fmt(trainBalance())}`
    : `📡 حي على ${acc.name}: السوق المباشر برصيد وهمي ${fmt(trainBalance())}`);
}

function trainBalance() {
  const v = Number($('#train-balance').value);
  return Number.isFinite(v) && v >= 10 ? v : 1000;
}

async function grantReal(acc) {
  const g = state?.graduation || { ok: false, checks: [] };
  openModal(`<h3>💰 إذن التداول بأموال حقيقية</h3>
    <p>حساب: <b>${esc(acc.name)}</b> <span dir="ltr">#${esc(acc.login)} @ ${esc(acc.server)}</span></p>
    <label>المبلغ اللي تسمح للشركة تتداول بيه (بعملة الحساب)
      <input id="cap" type="number" min="10" step="10" value="${acc.capital || 100}" dir="ltr"></label>
    <p class="hint">الشركة تحسب حجم كل صفقة من هذا المبلغ (مو من كل رصيدك): تخاطر بـ 1% منه بكل صفقة، وإذا خلص توقف.</p>
    <div class="checks"><b>امتحان التخرج: ${g.ok ? '<span class="good">نجح ✅</span>' : '<span class="warn">بعد ما نجح</span>'}</b>
      ${g.checks.map((c) => `<div>${c.ok ? '✅' : '⬜'} <span dir="ltr">${esc(c.text)}</span></div>`).join('')}</div>
    ${g.ok ? '' : `<label class="check risk"><input type="checkbox" id="accept"> أفهم إن الشركة بعدها ما نجحت بالامتحان، وممكن أخسر هذا المبلغ كله.</label>`}
    <div class="row modal-btns"><button class="btn gold" id="grant-ok">💰 أعطي الإذن</button><button class="btn ghost" id="grant-no">إلغاء</button></div>
    <div class="form-error" id="grant-err"></div>`);
  $('#grant-no').addEventListener('click', closeModal);
  $('#grant-ok').addEventListener('click', async () => {
    try {
      await api('POST', `accounts/${acc.id}/real`, { capital: Number($('#cap').value), accept_unready: !!$('#accept')?.checked });
      closeModal();
      toast('✅ انعطى الإذن. اضغط «💰 دز تداول بأموال حقيقية» حتى تبدي.');
      loadAccounts();
    } catch (e) { $('#grant-err').textContent = e.message; }
  });
}

function resetForm() {
  const f = $('#acc-form');
  f.reset();
  f.elements.id.value = '';
  f.elements.password.placeholder = 'كلمة سر التداول (Master password)';
  f.elements.token.placeholder = 'يبقى بس بهذا الجهاز';
  $('#form-title').textContent = '➕ إضافة حساب JustMarkets / MT5';
  platformFields();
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
// MT5 on this Windows PC needs the password (and maybe the terminal path); MetaApi needs its account id, region, token
function platformFields() {
  const cloud = $('#acc-platform').value === 'metaapi';
  $('#acc-form').classList.toggle('cloud', cloud);
}
$('#acc-platform').addEventListener('change', platformFields);
platformFields();

// ------------------------------------------------------------ controls
function showTab(name) {
  document.querySelectorAll('.tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.id === `tab-${name}`));
}
document.querySelectorAll('.tabs button').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));
$('#btn-panel').addEventListener('click', () => document.body.classList.toggle('sheet-open'));

for (const [id, m] of [['#btn-train', 'train'], ['#btn-live', 'live']]) {
  $(id).addEventListener('click', async () => {
    try { await startMode(m); } catch (e) { toast(e.message, true); }
  });
}
$('#train-balance').addEventListener('input', () => { localStorage.setItem('train-balance', String(trainBalance())); renderTrainButton(); });
if (localStorage.getItem('train-balance')) $('#train-balance').value = localStorage.getItem('train-balance');
$('#btn-stop').addEventListener('click', async () => {
  try { await api('POST', 'stop'); toast('⏹ جاري الإيقاف...'); } catch (e) { toast(e.message, true); }
});

function localAccountsTab() {
  $('#acc-form').classList.add('hidden');
  $('#acc-list').innerHTML = `<div class="card">
    <h3>📱 هذا تطبيق الموبايل</h3>
    <p class="hint">هنا الشركة تتدرب على <b>أسعار السوق الحقيقية</b> (اليورو والذهب كل ساعة، سنين) بنفس خوارزمية التداول الحقيقي،
    بالرصيد الوهمي اللي تحدده فوق. كل شمعة يتعلمون منها مرة وحدة بس، فالخبرة والمستوى حقيقيين.</p>
    <p class="hint">مخ الشركة ينحفظ: <b>${esc(state?.engine?.brain_where || 'هذا الجهاز')}</b>.</p>
    <p class="hint">ربط حسابات <b>JustMarkets / MT5</b>، والتداول الورقي والديمو على السوق المباشر، والتداول <b>بأموال حقيقية</b> بإذنك،
    يصير من نفس الشركة لما تشتغل <b>برّه</b> تطبيق Claude: على موبايل أندرويد، أو كمبيوتر ويندوز، أو VPS.</p>
    ${ANDROID_STEPS}
    <a class="btn ghost" href="https://github.com/Mortada2003/iq/tree/ccr-f96d9c25-oo9ndt/trading_firm">⬇️ البرنامج والشرح على GitHub</a>
  </div>`;
}

(async () => {
  await detectMode();
  if (local) {
    state = local.snapshot(0);
    localAccountsTab();
    $('#train-speed').value = '10';
    try { await api('POST', 'training/start', { balance: trainBalance(), speed: 10 }); } catch { /* already running */ }
  } else {
    loadAccounts().catch(() => {});
  }
  if (window.matchMedia('(max-width: 900px)').matches) document.body.classList.add('sheet-open');
  // keep the building below the header bar on phones
  const fitTop = () => document.documentElement.style.setProperty('--top', `${$('.topbar').getBoundingClientRect().bottom + 4}px`);
  new ResizeObserver(fitTop).observe($('.topbar'));
  poll();
})();
