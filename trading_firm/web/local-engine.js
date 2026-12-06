// The whole firm running inside the browser (phone app / no Python server).
// A faithful port of firm/*.py: same floors, same votes, same learning rules, same knowledge book.
// It trains on REAL market history (EURUSD + gold, H1, year after year) with a virtual balance you choose.
// Real MT5 trading (demo, paper, real money) needs the Windows PC version.

const CFG = {
  timeframe: 'H1', tfMinutes: 60, symbols: ['EURUSD', 'XAUUSD'],
  graduation: { min_trades: 50, min_profit_factor: 1.2, max_drawdown_r: 10.0 },
  trade: { sl_atr: 1.5, rr: 2.0, shadow_max_bars: 96, shadow_cooldown_bars: 4 },
  makers: { consensus: 'weighted', threshold: 0.3, min_agree: 2, trust_prior: 20, trust_strength: 2.0 },
  reviewers: { learning_rate: 0.05 },
  leadership: { risk_per_trade_pct: 1.0, max_daily_loss_pct: 3.0, max_drawdown_pct: 15.0, max_open_positions: 2,
    max_open_per_symbol: 1, pause_after_losses: 4, pause_bars: 16, session_min_samples: 12, experience_k: 15,
    experience_min_memory: 40, experience_min_r: -0.05 },
  backtest: { spread_points: 15, point: 0.00001, tick_size: 0.00001, tick_value: 1.0,
    volume_min: 0.01, volume_max: 100, volume_step: 0.01 },
};
// Real hourly prices. data/manifest.json lists every file (EURUSD + XAUUSD, one per year, see data/README.md);
// this one is the fallback when there is no manifest (from backtesting.py, AGPL-3.0).
const DATA = [{ symbol: 'EURUSD', tf: 'H1', url: 'data/EURUSD_H1_2017-2018.csv', chunk: '2017' }];
const TAIL = 300;                 // bars carried into the next year's file so indicators never restart
// a standard 1-lot contract in USD, like firm/data.py guess_spec
function specFor(sym) {
  const b = CFG.backtest, vol = { volume_min: b.volume_min, volume_max: b.volume_max, volume_step: b.volume_step };
  if (sym.startsWith('XAU')) return { point: 0.01, tick_size: 0.01, tick_value: 1.0, ...vol };
  return { point: b.point, tick_size: b.tick_size, tick_value: b.tick_value, ...vol };
}
const WARMUP = 210;
const STORE = 'trading-firm-brain-v2';
const FEATURES = ['trend', 'rsi', 'adx', 'vol', 'mom', 'score', 'body'];
const SEEN_GAP = 4 * 86400000;
const XP_PER_LEVEL = 100;
const MAX_ITEMS = 1200;          // the phone keeps the newest 1200 entries (all XP still counts)
const MEM_KEEP = 1500;           // experience memory per symbol on the phone

const fnum = (x, d = 0) => (Number.isFinite(x) ? x : d);
const clip = (x, a, b) => Math.max(a, Math.min(b, x));
const r3 = (x) => Math.round(x * 1000) / 1000;
const tstr = (ms) => new Date(ms).toISOString().slice(0, 19).replace('T', ' ');
const tms = (s) => Date.parse(String(s).replace(' ', 'T') + 'Z');
const uid = () => Math.random().toString(16).slice(2, 12).padEnd(10, '0');
const sgn = (x, d = 2) => `${x >= 0 ? '+' : ''}${x.toFixed(d)}`;

// ------------------------------------------------------------ real market data
function parseCsv(text) {
  const lines = text.trim().split(/\r?\n/);
  const head = lines[0].split(',').map((h) => h.trim().toLowerCase());
  const col = (n) => head.indexOf(n);
  const ti = col('time') >= 0 ? col('time') : 0, o = col('open'), h = col('high'), l = col('low'), c = col('close');
  const out = [];
  for (let i = 1; i < lines.length; i++) {
    const f = lines[i].split(',');
    const time = tms(f[ti]);
    if (Number.isFinite(time)) out.push({ time, open: +f[o], high: +f[h], low: +f[l], close: +f[c] });
  }
  return out.sort((a, b) => a.time - b.time);
}

function addIndicators(b) {
  const N = b.length, c = b.map((x) => x.close), h = b.map((x) => x.high), l = b.map((x) => x.low), o = b.map((x) => x.open);
  const ewm = (a, alpha) => { const out = new Array(N); let v = a[0]; for (let i = 0; i < N; i++) { v = i ? alpha * a[i] + (1 - alpha) * v : a[0]; out[i] = v; } return out; };
  const ema = (a, n) => ewm(a, 2 / (n + 1));
  const wilder = (a, n) => ewm(a, 1 / n);
  const tr = c.map((_, i) => (i ? Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1])) : h[i] - l[i]));
  const atr = wilder(tr, 14);
  const d = c.map((x, i) => (i ? x - c[i - 1] : 0));
  const g = wilder(d.map((x) => Math.max(x, 0)), 14), ls = wilder(d.map((x) => Math.max(-x, 0)), 14);
  const rsi = g.map((x, i) => (ls[i] ? 100 - 100 / (1 + x / ls[i]) : 50));
  const pdm = [], mdm = [];
  for (let i = 0; i < N; i++) {
    const up = i ? h[i] - h[i - 1] : 0, dn = i ? l[i - 1] - l[i] : 0;
    pdm.push(up > dn && up > 0 ? up : 0); mdm.push(dn > up && dn > 0 ? dn : 0);
  }
  const pdi = wilder(pdm, 14).map((x, i) => (atr[i] ? (100 * x) / atr[i] : 0));
  const mdi = wilder(mdm, 14).map((x, i) => (atr[i] ? (100 * x) / atr[i] : 0));
  const adx = wilder(pdi.map((x, i) => (x + mdi[i] ? (100 * Math.abs(x - mdi[i])) / (x + mdi[i]) : 0)), 14);
  const e12 = ema(c, 12), e26 = ema(c, 26), macd = e12.map((x, i) => x - e26[i]), sig = ema(macd, 9);
  const ef = ema(c, 20), es = ema(c, 50), e200 = ema(c, 200);
  return b.map((bar, i) => {
    const r = { ...bar, ema_fast: ef[i], ema_slow: es[i], ema200: e200[i], rsi: rsi[i], atr: atr[i], adx: adx[i],
      macd_hist: macd[i] - sig[i] };
    if (i >= 19) {
      let s = 0, s2 = 0;
      for (let j = i - 19; j <= i; j++) { s += c[j]; s2 += c[j] * c[j]; }
      const m = s / 20, sd = Math.sqrt(Math.max(0, s2 / 20 - m * m));
      Object.assign(r, { bb_mid: m, bb_up: m + 2 * sd, bb_lo: m - 2 * sd });
    }
    if (i >= 20) {
      let hi = -Infinity, lo = Infinity;
      for (let j = i - 20; j < i; j++) { hi = Math.max(hi, h[j]); lo = Math.min(lo, l[j]); }
      Object.assign(r, { don_hi: hi, don_lo: lo });
    }
    if (i >= 49) {
      const from = Math.max(0, i - 199), n = i - from + 1;
      let less = 0, eq = 0;
      for (let j = from; j <= i; j++) { if (atr[j] < atr[i]) less++; else if (atr[j] === atr[i]) eq++; }
      r.atr_rank = (less + (eq + 1) / 2) / n;
    }
    const a = atr[i] || NaN;
    r.dist200 = (c[i] - e200[i]) / a; r.body = (c[i] - o[i]) / a; r.macd_atr = r.macd_hist / a;
    return r;
  });
}

// ------------------------------------------------------------ exits
function checkExit(dir, sl, tp, bar, spread) {
  const { open: o, high: h, low: l } = bar;
  if (dir > 0) {
    if (o <= sl) return o; if (l <= sl) return sl; if (o >= tp) return o; if (h >= tp) return tp;
  } else {
    const ao = o + spread, ah = h + spread, al = l + spread;
    if (ao >= sl) return ao; if (ah >= sl) return sl; if (ao <= tp) return ao; if (al <= tp) return tp;
  }
  return null;
}
const markPrice = (dir, bar, spread) => (dir > 0 ? bar.close : bar.close + spread);

// ------------------------------------------------------------ agents
class Agent {
  constructor(name) { this.name = name; this.state = {}; this.stats = { right: 0, wrong: 0 }; }
  score(ok) { this.stats[ok ? 'right' : 'wrong'] += 1; }
  get accuracy() { const n = this.stats.right + this.stats.wrong; return n ? this.stats.right / n : 0; }
  load(d) { Object.assign(this.state, d?.state || {}); Object.assign(this.stats, d?.stats || {}); }
  dump() { return { state: this.state, stats: this.stats }; }
}

class Maker extends Agent {
  constructor(name, idea) { super(name); this.idea = idea; }
  perf(s) { this.state.perf ??= {}; return (this.state.perf[s] ??= [0, 0]); }
  weight(s) {
    const [n, tot] = this.perf(s);
    return clip(Math.exp(CFG.makers.trust_strength * (tot / (n + CFG.makers.trust_prior))), 0.2, 5);
  }
  vote(ctx) {
    const [d, c, why] = this.idea(ctx.row, ctx.prev);
    return { agent: this.name, direction: d, confidence: r3(clip(c, 0, 1)), reason: why, weight: r3(this.weight(ctx.symbol)) };
  }
  learn(s, v, dir, R) {
    if (!v.direction) return null;
    const agree = v.direction === dir ? 1 : -1, r = clip(R, -1, CFG.trade.rr), old = this.weight(s), p = this.perf(s);
    p[0] += 1; p[1] += v.confidence * agree * r;
    this.score(agree * R > 0);
    const nw = this.weight(s);
    return Math.abs(nw - old) >= 0.01 ? `${this.name} trust ${old.toFixed(2)}->${nw.toFixed(2)}` : null;
  }
}

const MAKERS = () => [
  new Maker('TrendMaker', (r) => {
    const atr = fnum(r.atr, 1e-9) || 1e-9, gap = (fnum(r.ema_fast) - fnum(r.ema_slow)) / atr;
    if (gap > 0 && r.close > r.ema_fast) return [1, Math.min(1, Math.abs(gap)), `EMA20>EMA50 by ${gap.toFixed(2)} ATR`];
    if (gap < 0 && r.close < r.ema_fast) return [-1, Math.min(1, Math.abs(gap)), `EMA20<EMA50 by ${gap.toFixed(2)} ATR`];
    return [0, 0, 'no clear trend'];
  }),
  new Maker('MomentumMaker', (r, p) => {
    const h = fnum(r.macd_hist), ph = fnum(p.macd_hist), c = Math.min(1, Math.abs(fnum(r.macd_atr)) * 5);
    if (h > 0 && h > ph) return [1, c, 'MACD momentum rising'];
    if (h < 0 && h < ph) return [-1, c, 'MACD momentum falling'];
    return [0, 0, 'momentum fading'];
  }),
  new Maker('ReversalMaker', (r, p) => {
    const x = fnum(r.rsi, 50), px = fnum(p.rsi, 50);
    if (Math.min(x, px) < 30 && x > px) return [1, 0.3 + (30 - Math.min(x, px)) / 30, `RSI oversold turning up (${x.toFixed(0)})`];
    if (Math.max(x, px) > 70 && x < px) return [-1, 0.3 + (Math.max(x, px) - 70) / 30, `RSI overbought turning down (${x.toFixed(0)})`];
    return [0, 0, 'RSI neutral'];
  }),
  new Maker('BreakoutMaker', (r) => {
    const atr = fnum(r.atr, 1e-9) || 1e-9, hi = fnum(r.don_hi, Infinity), lo = fnum(r.don_lo, -Infinity);
    if (r.close > hi) return [1, 0.4 + (r.close - hi) / atr, 'broke 20-bar high'];
    if (r.close < lo) return [-1, 0.4 + (lo - r.close) / atr, 'broke 20-bar low'];
    return [0, 0, 'inside range'];
  }),
  new Maker('BandMaker', (r, p) => {
    if (p.close < fnum(p.bb_lo, -Infinity) && r.close > fnum(r.bb_lo, Infinity)) return [1, 0.7, 're-entered lower Bollinger band'];
    if (p.close > fnum(p.bb_up, Infinity) && r.close < fnum(r.bb_up, -Infinity)) return [-1, 0.7, 're-entered upper Bollinger band'];
    return [0, 0, 'inside bands'];
  }),
];

function floorDecision(votes) {
  const mc = CFG.makers, tw = votes.reduce((a, v) => a + v.weight, 0) || 1;
  const score = votes.reduce((a, v) => a + v.weight * v.confidence * v.direction, 0) / tw;
  const dir = score > 0 ? 1 : score < 0 ? -1 : 0;
  const agree = votes.filter((v) => dir && v.direction === dir), against = votes.filter((v) => dir && v.direction === -dir);
  if (!dir || agree.length < mc.min_agree) return [0, score, 'not enough makers agree'];
  if (mc.consensus === 'unanimous' && against.length) return [0, score, 'makers split (unanimous mode)'];
  if (Math.abs(score) < mc.threshold) return [0, score, `weak consensus ${score.toFixed(2)}`];
  return [dir, score, `${agree.length} makers agree, score ${score >= 0 ? '+' : ''}${score.toFixed(2)}`];
}

class Reviewer extends Agent {
  constructor(name, what, unit, init, lo, hi, metric, hard) { super(name); Object.assign(this, { what, unit, init, lo, hi, metric, hard }); }
  limit(s) { this.state.limit ??= {}; return this.state.limit[s] ?? this.init; }
  review(ctx, p) {
    const m = Math.round(this.metric(ctx, p) * 1e4) / 1e4, hv = this.hard?.(ctx);
    if (hv) return { agent: this.name, approve: false, reason: hv, metric: m, learnable: false };
    const lim = this.limit(ctx.symbol), ok = m <= lim;
    return { agent: this.name, approve: ok, reason: `${this.what} ${m.toFixed(2)}${this.unit} ${ok ? '<=' : '>'} limit ${lim.toFixed(2)}`, metric: m, learnable: true };
  }
  learn(s, op, R) {
    if (!op.learnable || op.metric == null) return null;
    const right = op.approve === R > 0;
    this.score(right);
    if (right) return null;
    const mag = Math.min(Math.abs(R), CFG.trade.rr), old = this.limit(s), span = this.hi - this.lo;
    const step = CFG.reviewers.learning_rate * mag * (op.metric - old);
    let nw = old + clip(step, -0.05 * span * mag, 0.05 * span * mag);
    const nudge = 0.01 * span * mag;
    nw = op.approve ? Math.min(nw, old - nudge) : Math.max(nw, old + nudge);
    nw = clip(nw, this.lo, this.hi);
    this.state.limit[s] = nw;
    return `${this.name} ${nw > old ? 'loosened' : 'tightened'} ${old.toFixed(2)}->${nw.toFixed(2)}`;
  }
}

const REVIEWERS = () => [
  new Reviewer('TrendGuard', 'counter-trend', 'ATR', 0.5, -1, 3, (c, p) => -p.direction * fnum(c.row.dist200)),
  new Reviewer('VolatilityGuard', 'volatility rank', '', 0.9, 0.5, 1, (c) => fnum(c.row.atr_rank, 0.5),
    (c) => (fnum(c.row.atr_rank, 0.5) < 0.08 ? 'market is dead (volatility rank < 0.08)' : null)),
  new Reviewer('ChaseGuard', 'chase candle', 'ATR', 1.5, 0.6, 4, (c, p) => Math.max(0, p.direction * fnum(c.row.body))),
  new Reviewer('CostGuard', 'spread/stop', '', 0.1, 0.03, 0.25, (c, p) => (p.sl_dist > 0 ? p.spread / p.sl_dist : 1)),
  new Reviewer('ExhaustionGuard', 'RSI stretch', '', 75, 60, 90, (c, p) => (p.direction > 0 ? fnum(c.row.rsi, 50) : 100 - fnum(c.row.rsi, 50))),
];


// ------------------------------------------------------------ floor 3: leadership
const AR = {
  TrendMaker: 'صانع الترند', MomentumMaker: 'صانع الزخم', ReversalMaker: 'صانع الارتداد', BreakoutMaker: 'صانع الكسر',
  BandMaker: 'صانع البولنجر', TrendGuard: 'حارس الترند', VolatilityGuard: 'حارس التذبذب', ChaseGuard: 'حارس المطاردة',
  CostGuard: 'حارس التكلفة', ExhaustionGuard: 'حارس التشبع', RiskOfficer: 'مدير المخاطر', SessionManager: 'مدير الأوقات',
  ExperienceDirector: 'مدير الخبرة', MistakeKeeper: 'حافظ الأخطاء', CEO: 'المدير التنفيذي',
};
const no = (agent, reason, metric = null, learnable = false) => ({ agent, approve: false, reason, metric, learnable });
const yes = (agent, reason, metric = null, learnable = false) => ({ agent, approve: true, reason, metric, learnable });

class Leader extends Agent {
  constructor(name) { super(name); this.notes = []; }
  grade(op, R) { if (op.learnable) this.score(op.approve === R > 0); }
}

class RiskOfficer extends Leader {
  constructor() { super('RiskOfficer'); Object.assign(this.state, { mult: 1, consec_losses: 0, pause_until: '', peak: 0, day: '', day_start: 0 }); }
  useAccount(key) {
    if (this.state.account === key) return;
    Object.assign(this.state, { account: key, mult: 1, consec_losses: 0, pause_until: '', peak: 0, day: '', day_start: 0 });
  }
  review(ctx) {
    const L = CFG.leadership, s = this.state, day = tstr(ctx.time).slice(0, 10);
    if (s.day !== day) { s.day = day; s.day_start = ctx.balance; }
    s.peak = Math.max(s.peak, ctx.equity);
    if (s.pause_until && ctx.time < tms(s.pause_until)) return no(this.name, `cooling off after losses until ${s.pause_until}`);
    if (s.day_start > 0) { const dl = ((s.day_start - ctx.equity) / s.day_start) * 100; if (dl >= L.max_daily_loss_pct) return no(this.name, `daily loss ${dl.toFixed(1)}% hit limit`); }
    if (s.peak > 0) { const dd = ((s.peak - ctx.equity) / s.peak) * 100; if (dd >= L.max_drawdown_pct) return no(this.name, `drawdown ${dd.toFixed(1)}% - firm halted, review needed`); }
    if (ctx.open_symbol >= L.max_open_per_symbol) return no(this.name, 'already in a trade on this symbol');
    if (ctx.open_total >= L.max_open_positions) return no(this.name, 'max open positions reached');
    return yes(this.name, `risk OK, size x${s.mult.toFixed(2)}`);
  }
  learn(p, op, R, real, when) {
    if (!real) return null;
    const s = this.state, L = CFG.leadership, old = s.mult;
    if (R > 0) { s.consec_losses = 0; s.mult = Math.min(1, s.mult * 1.15); } else { s.consec_losses += 1; s.mult = Math.max(0.25, s.mult * 0.8); }
    let msg = `RiskOfficer size x${old.toFixed(2)}->x${s.mult.toFixed(2)}`;
    if (s.consec_losses >= L.pause_after_losses) {
      s.pause_until = tstr(when + CFG.tfMinutes * L.pause_bars * 60000); s.consec_losses = 0;
      msg += `, pause until ${s.pause_until}`;
    }
    return msg;
  }
}

class SessionManager extends Leader {
  constructor() { super('SessionManager'); }
  cell(sym, h) { this.state.hours ??= {}; this.state.hours[sym] ??= {}; return (this.state.hours[sym][h] ??= [0, 0]); }
  review(ctx, p) {
    const [n, t] = this.cell(ctx.symbol, p.hour), need = CFG.leadership.session_min_samples, hh = String(p.hour).padStart(2, '0');
    if (n < need) return yes(this.name, `hour ${hh}: still learning (${n}/${need})`);
    const avg = t / n, blocked = !!(this.state.blocked ??= {})[`${ctx.symbol}:${p.hour}`];
    return { agent: this.name, approve: !blocked, reason: `hour ${hh}: avg ${sgn(avg)}R over ${n} ideas${blocked ? ' (blocked)' : ''}`, metric: r3(avg), learnable: true };
  }
  learn(p, op, R) {
    this.grade(op, R);
    const c = this.cell(p.symbol, p.hour);
    c[0] += 1; c[1] += R;
    const after = c[1] / c[0], key = `${p.symbol}:${p.hour}`, flags = (this.state.blocked ??= {}), was = !!flags[key];
    let now = was;
    if (c[0] >= CFG.leadership.session_min_samples) now = after < -0.1 ? true : after > 0.1 ? false : was;
    flags[key] = now;
    if (now === was) return null;
    const hh = String(p.hour).padStart(2, '0');
    this.notes.push(['hour', `الساعة ${hh}:00 على ${p.symbol} صارت ` + (now
      ? `ممنوعة: آخر ${c[0]} فكرة بهالساعة متوسطها ${sgn(after)}R خسارة.`
      : `مفتوحة: آخر ${c[0]} فكرة بهالساعة متوسطها ${sgn(after)}R ربح.`)]);
    return `SessionManager hour ${hh} now ${now ? 'BLOCKED' : 'OPEN'} (${sgn(after)}R)`;
  }
}

class ExperienceDirector extends Leader {
  constructor() { super('ExperienceDirector'); }
  mem(s) { this.state.mem ??= {}; return (this.state.mem[s] ??= []); }
  review(ctx, p) {
    const L = CFG.leadership, mem = this.mem(ctx.symbol);
    if (mem.length < L.experience_min_memory) return yes(this.name, `memory ${mem.length}/${L.experience_min_memory} - still learning`);
    const k = FEATURES.length, mu = new Array(k).fill(0), sd = new Array(k).fill(0);
    for (const m of mem) for (let j = 0; j < k; j++) mu[j] += m[j] / mem.length;
    for (const m of mem) for (let j = 0; j < k; j++) sd[j] += (m[j] - mu[j]) ** 2 / mem.length;
    for (let j = 0; j < k; j++) sd[j] = Math.sqrt(sd[j]) || 1;
    const x = FEATURES.map((f) => p.features[f]);
    const near = mem.map((m) => [Math.hypot(...x.map((v, j) => (m[j] - v) / sd[j])), m[k]])
      .sort((a, b) => a[0] - b[0]).slice(0, Math.min(L.experience_k, mem.length)).map((z) => z[1]);
    const avg = near.reduce((a, b) => a + b, 0) / near.length, wins = near.filter((r) => r > 0).length / near.length;
    return { agent: this.name, approve: avg >= L.experience_min_r, reason: `${near.length} similar past setups: avg ${sgn(avg)}R, win ${Math.round(wins * 100)}%`, metric: r3(avg), learnable: true };
  }
  learn(p, op, R) {
    this.grade(op, R);
    const mem = this.mem(p.symbol);
    mem.push([...FEATURES.map((f) => Math.round(p.features[f] * 1e4) / 1e4), r3(R)]);
    if (mem.length > MEM_KEEP) mem.splice(0, mem.length - MEM_KEEP);
    this.state.total ??= {};
    const n = (this.state.total[p.symbol] = (this.state.total[p.symbol] || 0) + 1);
    if (n === CFG.leadership.experience_min_memory) {
      this.notes.push(['memory', `صار عنده ${n} صفقة بالذاكرة على ${p.symbol}، ومن هسه يقارن كل فكرة جديدة بأشباهها القديمة ويرفض اللي تشبه الخاسرة.`]);
      return `ExperienceDirector now has enough memory for ${p.symbol} and starts judging`;
    }
    if (n % 100 === 0) {
      const wins = mem.slice(-100).filter((m) => m[m.length - 1] > 0).length;
      this.notes.push(['memory', `ذاكرته على ${p.symbol} وصلت ${n} صفقة. بآخر 100: ${wins} ربحت و${100 - wins} خسرت، وصار يميّز أشباهها بدقة أكبر.`]);
    }
    return null;
  }
}

const TREND = { with: 'ويا الترند الكبير', against: 'عكس الترند الكبير', flat: 'والسوق بدون ترند واضح' };
const RSI = { low: 'والزخم بعده بأوله', mid: 'والزخم متوسط', high: 'والزخم عالي', stretched: 'والزخم مستنفد (RSI متشبع)' };
const VOL = { calm: 'والسوق هادي', normal: 'والتذبذب طبيعي', wild: 'والسوق متقلب' };
const SESSION = { asia: 'وقت جلسة آسيا (00-07)', london: 'وقت جلسة لندن (07-12)', newyork: 'وقت جلسة نيويورك (12-17)', late: 'آخر النهار (17-24)' };

function signature(p) {
  const f = p.features, h = p.hour;
  const trend = f.trend > 0.3 ? 'with' : f.trend < -0.3 ? 'against' : 'flat';
  const rsi = f.rsi < 40 ? 'low' : f.rsi < 60 ? 'mid' : f.rsi < 70 ? 'high' : 'stretched';
  const vol = f.vol < 0.33 ? 'calm' : f.vol < 0.66 ? 'normal' : 'wild';
  const session = h < 7 ? 'asia' : h < 12 ? 'london' : h < 17 ? 'newyork' : 'late';
  return `${p.symbol}|${p.direction}|${trend}|${rsi}|${vol}|${session}`;
}
function describe(sig) {
  const [sym, d, trend, rsi, vol, session] = sig.split('|');
  return `${d === '1' ? 'شراء' : 'بيع'} ${sym} ${TREND[trend]} ${RSI[rsi]} ${VOL[vol]} ${SESSION[session]}`;
}

class MistakeKeeper extends Leader {
  constructor() { super('MistakeKeeper'); }
  book() { return (this.state.sig ??= {}); } // signature -> [n, sum_r, losses, avoided, active]
  static MILESTONES = [1, 3, 10, 25, 50, 100, 250, 500];
  bad(rec) { return rec.length > 4 && rec[4] === 1; }
  judge(rec) {
    while (rec.length < 5) rec.push(0);
    const avg = rec[1] / rec[0];
    if (!rec[4] && rec[0] >= 3 && rec[2] >= 3 && avg < 0) rec[4] = 1;
    else if (rec[4] && avg > 0.15) rec[4] = 0;
  }
  review(ctx, p) {
    const rec = this.book()[signature(p)];
    if (rec && this.bad(rec)) return no(this.name, `known mistake: ${rec[2]} losses in ${rec[0]} (${sgn(rec[1] / rec[0])}R avg)`, r3(rec[1] / rec[0]), true);
    return yes(this.name, rec ? `seen ${rec[0]}x, avg ${sgn(rec[1] / rec[0])}R` : 'new setup');
  }
  learn(p, op, R) {
    const sig = signature(p), rec = (this.book()[sig] ??= [0, 0, 0, 0, 0]), wasBad = this.bad(rec);
    rec[0] += 1; rec[1] = Math.round((rec[1] + R) * 1e4) / 1e4; rec[2] += R < 0 ? 1 : 0;
    this.judge(rec);
    const nowBad = this.bad(rec);
    if (op.learnable) this.score(op.approve === R > 0);
    const desc = describe(sig);
    if (nowBad && !wasBad) {
      this.notes.push(['rule', `قاعدة جديدة - ممنوع: ${desc}. جربناها ${rec[0]} مرات وخسرنا ${rec[2]} (المجموع ${sgn(rec[1], 1)} R). ما راح نكررها.`]);
      return `MistakeKeeper new rule: never ${sig}`;
    }
    if (wasBad && !nowBad) {
      this.notes.push(['rule', `شلنا قاعدة: ${desc}. الأدلة الجديدة بيّنت إنها مو غلطة دائماً (${rec[0]} مرات، المجموع ${sgn(rec[1], 1)} R).`]);
      return `MistakeKeeper lifted rule ${sig}`;
    }
    if (wasBad && !op.approve && R < 0) {
      rec[3] += 1;
      if (MistakeKeeper.MILESTONES.includes(rec[3])) {
        this.notes.push(['avoided', `منعنا تكرار غلطة: ${desc}. الصفقة جانت راح تخسر ${sgn(R)}R (هاي المرة رقم ${rec[3]} اللي القاعدة تحمينا بيها).`]);
      }
      return `MistakeKeeper avoided a repeat of ${sig}`;
    }
    return null;
  }
  get rules() {
    return Object.entries(this.book()).filter(([, v]) => this.bad(v))
      .map(([k, v]) => ({ text: describe(k), n: v[0], sum_r: v[1], losses: v[2], avoided: v[3] }));
  }
}

// ------------------------------------------------------------ the knowledge book: 1 real change = 1 XP
const LIMIT_MEANING = {
  TrendGuard: 'أقصى تداول عكس الترند الكبير (ATR)', VolatilityGuard: 'أعلى تذبذب مسموح (ترتيب 0-1)',
  ChaseGuard: 'أكبر شمعة مسموح نلحكها (ATR)', CostGuard: 'أعلى نسبة سبريد إلى الستوب', ExhaustionGuard: 'أعلى RSI مسموح باتجاه الصفقة',
};
const SOURCE = { real: 'حساب حقيقي', demo: 'حساب ديمو', paper: 'تداول ورقي على السوق الحقيقي', history: 'تدريب على تاريخ السوق الحقيقي',
  backtest: 'اختبار تاريخي', simulation: 'محاكاة', shadow: 'فكرة مرفوضة تابعناها' };
const TIERS = ['ضعيف', 'عادي', 'موثوق', 'نجم'];
const tier = (w) => (w < 0.8 ? TIERS[0] : w < 1.25 ? TIERS[1] : w < 2 ? TIERS[2] : TIERS[3]);

class KnowledgeBook {
  constructor(s) { Object.assign(this, { xp: 0, items: [], anchors: {}, counts: {} }, s || {}); }
  dump() { return { xp: this.xp, items: this.items, anchors: this.anchors, counts: this.counts }; }
  get level() { return Math.floor(this.xp / XP_PER_LEVEL) + 1; }
  add(agent, kind, text, symbol, source, when, trade = '') {
    this.xp += 1;
    this.counts[kind] = (this.counts[kind] || 0) + 1;
    const item = { n: this.xp, level: this.level, time: tstr(when), agent, kind, symbol, text, source: SOURCE[source] || source, trade };
    this.items.push(item);
    if (this.items.length > MAX_ITEMS) this.items.splice(0, this.items.length - MAX_ITEMS);
    return item;
  }
  reviewMaker(m, sym, graded) {
    const key = `tier:${m.name}:${sym}`, w = m.weight(sym), t = tier(w), old = this.anchors[key] || 'عادي';
    if (t === old || graded < 5) return null;
    this.anchors[key] = t;
    const [n, total] = m.perf(sym), up = TIERS.indexOf(t) > TIERS.indexOf(old);
    return `${AR[m.name]} ${up ? 'ارتفع' : 'نزل'} من «${old}» إلى «${t}» على ${sym}: ثقة ×${w.toFixed(2)} بعد ${n} فكرة (متوسط ${sgn(n ? total / n : 0)}R بالفكرة). صوته صار ${up ? 'أقوى' : 'أضعف'} بالقرار.`;
  }
  reviewReviewer(r, sym) {
    const key = `limit:${r.name}:${sym}`, lim = r.limit(sym), old = this.anchors[key] ?? r.init;
    if (Math.abs(lim - old) < 0.1 * (r.hi - r.lo)) return null;
    this.anchors[key] = lim;
    const tighter = lim < old;
    return `${AR[r.name]} صار ${tighter ? 'أشد' : 'أرخى'} على ${sym}: ${LIMIT_MEANING[r.name] || 'الحد'} تغيّر من ${old.toFixed(2)} إلى ${lim.toFixed(2)}. `
      + (tighter ? 'الصفقات اللي وافق عليها بهالمنطقة جانت تخسر.' : 'الأفكار اللي رفضها بهالمنطقة جانت راح تربح.');
  }
}

// ------------------------------------------------------------ sizing + records
function lotSize(spec, slDist, risk) {
  if (slDist <= 0) return [null, 0];
  const lpl = (slDist / spec.tick_size) * spec.tick_value, step = spec.volume_step;
  let v = Math.floor(risk / lpl / step + 1e-9) * step;
  if (v < spec.volume_min) { if (spec.volume_min * lpl <= risk * 1.5) v = spec.volume_min; else return [null, 0]; }
  v = Math.round(Math.min(v, spec.volume_max) * 100) / 100;
  return [v, v * lpl];
}

function trackSummary(recs) {
  const rs = recs.map((r) => r.r);
  if (!rs.length) return { trades: 0, win_rate: 0, profit_factor: 0, expectancy_r: 0, max_dd_r: 0, net_r: 0 };
  const g = rs.filter((r) => r > 0).reduce((a, b) => a + b, 0), l = -rs.filter((r) => r < 0).reduce((a, b) => a + b, 0);
  let eq = 0, pk = 0, dd = 0;
  for (const r of rs) { eq += r; pk = Math.max(pk, eq); dd = Math.max(dd, pk - eq); }
  const net = rs.reduce((a, b) => a + b, 0);
  return { trades: rs.length, win_rate: rs.filter((r) => r > 0).length / rs.length, profit_factor: l ? g / l : null,
    expectancy_r: net / rs.length, max_dd_r: dd, net_r: net };
}

function graduation(track) {
  const recs = [...(track.demo || []), ...(track.paper || [])].sort((a, b) => (a.time < b.time ? -1 : 1));
  const g = CFG.graduation, s = trackSummary(recs), pf = s.profit_factor ?? Infinity;
  const checks = [
    { ok: s.trades >= g.min_trades, text: `demo/paper trades ${s.trades}/${g.min_trades}` },
    { ok: s.trades > 0 && pf >= g.min_profit_factor, text: `profit factor ${s.trades ? (s.profit_factor ?? Infinity).toFixed(2) : '0.00'} (need ${g.min_profit_factor})` },
    { ok: s.max_dd_r <= g.max_drawdown_r, text: `max drawdown ${s.max_dd_r.toFixed(1)}R (max ${g.max_drawdown_r})` },
  ];
  return { ok: checks.every((c) => c.ok), checks, need: g };
}

// ------------------------------------------------------------ virtual broker
class SimBroker {
  constructor(balance) { Object.assign(this, { balance, equity: balance, positions: new Map(), next: 800000001, last: {} }); }
  pnl(p, px) { const sp = specFor(p.symbol); return ((p.dir * (px - p.entry)) / sp.tick_size) * sp.tick_value * p.volume; }
  setBar(sym, bar, spread) {
    this.last[sym] = [bar, spread];
    const closed = [];
    for (const [t, p] of this.positions) {
      if (p.symbol !== sym || bar.time <= p.time) continue;
      const px = checkExit(p.dir, p.sl, p.tp, bar, p.spread);
      if (px != null) { const pr = this.pnl(p, px); this.balance += pr; this.positions.delete(t); closed.push([t, pr, bar.time]); }
    }
    let fl = 0;
    for (const p of this.positions.values()) { const [b, s] = this.last[p.symbol]; fl += this.pnl(p, markPrice(p.dir, b, s)); }
    this.equity = this.balance + fl;
    return closed;
  }
  quote(sym) { const [b, s] = this.last[sym]; return [b.close, b.close + s]; }
  count(sym) { let n = 0; for (const p of this.positions.values()) if (!sym || p.symbol === sym) n++; return n; }
  open(sym, dir, volume, sl, tp) {
    const [bid, ask] = this.quote(sym), [bar, spread] = this.last[sym], t = this.next++;
    this.positions.set(t, { symbol: sym, dir, entry: dir > 0 ? ask : bid, sl, tp, volume, time: bar.time, spread });
    return t;
  }
  list() {
    return [...this.positions].map(([t, p]) => { const [b, s] = this.last[p.symbol];
      return { ticket: t, symbol: p.symbol, side: p.dir > 0 ? 'BUY' : 'SELL', volume: p.volume, entry: p.entry, sl: p.sl, tp: p.tp, profit: Math.round(this.pnl(p, markPrice(p.dir, b, s)) * 100) / 100 }; });
  }
}

// ------------------------------------------------------------ the company
class Company {
  constructor(saved, emit) {
    this.emit = emit;
    this.makers = MAKERS(); this.reviewers = REVIEWERS();
    this.leaders = [new RiskOfficer(), new SessionManager(), new ExperienceDirector(), new MistakeKeeper()];
    this.by = Object.fromEntries(this.agents.map((a) => [a.name, a]));
    for (const a of this.agents) a.load(saved?.agents?.[a.name]);
    this.track = saved?.track || {};
    this.ceo = saved?.ceo || { proposals: 0, approved: 0, rejected: 0 };
    this.book = new KnowledgeBook(saved?.knowledge);
    this.seen = saved?.seen || {};              // symbol -> [[startMs, endMs], ...] already learned from
    this.shadows = saved?.shadows || [];
    this.lastIdea = saved?.last_idea || {};
    this.pending = new Map();                   // virtual trades die with the virtual broker
  }
  get agents() { return [...this.makers, ...this.reviewers, ...this.leaders]; }
  get risk() { return this.by.RiskOfficer; }
  dump() {
    return { agents: Object.fromEntries(this.agents.map((a) => [a.name, a.dump()])), track: this.track, ceo: this.ceo,
      knowledge: this.book.dump(), seen: this.seen, shadows: this.shadows, last_idea: this.lastIdea };
  }

  isSeen(sym, t) { return (this.seen[sym] || []).some(([a, b]) => a <= t && t <= b); }
  freshBar(sym, t) {
    if (this.isSeen(sym, t)) return false;
    const rs = (this.seen[sym] ??= []);
    const hit = rs.find((r) => (r[1] < t && t <= r[1] + SEEN_GAP) || (r[0] - SEEN_GAP <= t && t < r[0]));
    if (hit) { hit[0] = Math.min(hit[0], t); hit[1] = Math.max(hit[1], t); } else rs.push([t, t]);
    rs.sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const r of rs) {
      const last = merged[merged.length - 1];
      if (last && r[0] <= last[1] + SEEN_GAP) last[1] = Math.max(last[1], r[1]); else merged.push([r[0], r[1]]);
    }
    this.seen[sym] = merged;
    return true;
  }

  decide(ctx, broker) {
    if (!this.freshBar(ctx.symbol, ctx.time)) return;
    const votes = this.makers.map((m) => m.vote(ctx));
    const [dir, score, why] = floorDecision(votes);
    this.emit('scan', { symbol: ctx.symbol, time: tstr(ctx.time), score: r3(score), votes: votes.map((v) => ({ agent: v.agent, direction: v.direction })) });
    const atr = fnum(ctx.row.atr);
    if (!dir || atr <= 0) return;
    const t = CFG.trade, r = ctx.row, slDist = t.sl_atr * atr, entry = dir > 0 ? ctx.ask : ctx.bid;
    const p = { id: uid(), symbol: ctx.symbol, time: tstr(ctx.time), direction: dir, score, entry, sl: entry - dir * slDist,
      tp: entry + dir * t.rr * slDist, sl_dist: slDist, spread: ctx.ask - ctx.bid, hour: new Date(ctx.time).getUTCHours(),
      account_mode: ctx.account_mode, votes, reviews: [], leaders: [], approved: false, verdict: '', volume: 0, risk_money: 0, ticket: null,
      features: { trend: dir * fnum(r.dist200), rsi: dir > 0 ? fnum(r.rsi, 50) : 100 - fnum(r.rsi, 50), adx: fnum(r.adx),
        vol: fnum(r.atr_rank, 0.5), mom: dir * fnum(r.macd_atr), score: Math.abs(score), body: dir * fnum(r.body) } };
    p.reviews = this.reviewers.map((x) => x.review(ctx, p));
    p.leaders = this.leaders.map((x) => x.review(ctx, p));
    const blockers = [...p.reviews, ...p.leaders].filter((o) => !o.approve);
    if (blockers.length) p.verdict = 'REJECTED by ' + blockers.map((o) => `${o.agent} (${o.reason})`).join(', ');
    else {
      const risk = (ctx.balance * CFG.leadership.risk_per_trade_pct) / 100 * this.risk.state.mult;
      const [vol, real] = lotSize(ctx.spec, slDist, risk);
      if (vol == null) p.verdict = `REJECTED by CEO (minimum lot risks more than ${risk.toFixed(2)})`;
      else {
        const n = p.reviews.length + p.leaders.length;
        Object.assign(p, { approved: true, volume: vol, risk_money: real, verdict: `APPROVED by CEO - all ${n} agents agree, ${vol} lots, risk ${real.toFixed(2)}` });
        p.ticket = broker.open(ctx.symbol, dir, vol, p.sl, p.tp);
        this.pending.set(p.ticket, p);
      }
    }
    const key = `${ctx.symbol}:${dir}`, last = this.lastIdea[key];
    const fresh = last == null || ctx.time - last >= CFG.tfMinutes * t.shadow_cooldown_bars * 60000;
    if (!p.approved && fresh) this.shadows.push({ p, left: t.shadow_max_bars });
    if (p.approved || fresh) {
      this.ceo.proposals += 1; this.ceo[p.approved ? 'approved' : 'rejected'] += 1; this.lastIdea[key] = ctx.time;
      this.emit('decision', JSON.parse(JSON.stringify({ ...p, why })));
    }
  }

  updateShadows(sym, bar) {
    this.shadows = this.shadows.filter((s) => {
      const p = s.p;
      if (p.symbol !== sym || bar.time <= tms(p.time)) return true;
      let px = checkExit(p.direction, p.sl, p.tp, bar, p.spread);
      if (px == null) { if (--s.left > 0) return true; px = markPrice(p.direction, bar, p.spread); }
      this.learn(p, (p.direction * (px - p.entry)) / p.sl_dist, false, bar.time, '');
      return false;
    });
  }

  onClose(ticket, profit, when) {
    const p = this.pending.get(ticket);
    if (!p) return;
    this.pending.delete(ticket);
    const R = p.risk_money > 0 ? profit / p.risk_money : 0;
    (this.track[p.account_mode] ??= []).push({ r: r3(R), profit: Math.round(profit * 100) / 100, time: tstr(when), symbol: p.symbol });
    this.learn(p, R, true, when, Math.round(profit * 100) / 100);
  }

  learn(p, R, real, when, profit) {
    const ch = [];
    for (const v of p.votes) ch.push([v.agent, this.by[v.agent].learn(p.symbol, v, p.direction, R)]);
    for (const o of p.reviews) ch.push([o.agent, this.by[o.agent].learn(p.symbol, o, R)]);
    for (const o of p.leaders) ch.push([o.agent, this.by[o.agent].learn(p, o, R, real, when)]);
    this.writeKnowledge(p, R, real, when, profit);
    this.emit('lesson', { id: p.id, symbol: p.symbol, side: p.direction > 0 ? 'BUY' : 'SELL', kind: real ? 'REAL' : 'SHADOW',
      r: r3(R), profit, time: tstr(when), changes: ch.filter(([, m]) => m).map(([agent, text]) => ({ agent, text })) });
  }

  writeKnowledge(p, R, real, when, profit) {
    const source = real ? p.account_mode : 'shadow', before = this.book.level, fresh = [];
    const add = (agent, kind, text) => fresh.push(this.book.add(agent, kind, text, p.symbol, source, when, p.id));
    if (real) {
      const makers = p.votes.filter((v) => v.direction === p.direction).map((v) => AR[v.agent]).join('، ');
      const money = typeof profit === 'number' ? ` (${sgn(profit)})` : '';
      add('CEO', 'trade', `صفقة ${p.direction > 0 ? 'شراء' : 'بيع'} ${p.symbol} ${R > 0 ? 'ربحت' : 'خسرت'} ${sgn(R)}R${money}. اقترحها: ${makers}. انحفظت بالذاكرة وكل عضو صحّح نفسه حسب نتيجتها.`);
    }
    for (const v of p.votes) {
      if (!v.direction) continue;
      const m = this.by[v.agent], text = this.book.reviewMaker(m, p.symbol, m.perf(p.symbol)[0]);
      if (text) add(m.name, 'trust', text);
    }
    for (const o of p.reviews) {
      const text = this.book.reviewReviewer(this.by[o.agent], p.symbol);
      if (text) add(o.agent, 'limit', text);
    }
    for (const ld of this.leaders) { for (const [kind, text] of ld.notes) add(ld.name, kind, text); ld.notes.length = 0; }
    for (const it of fresh) this.emit('knowledge', { ...it, xp: this.book.xp });
    if (this.book.level > before) this.emit('levelup', { level: this.book.level, xp: this.book.xp });
  }
}

// ------------------------------------------------------------ where the brain lives
// In the Claude app: this person's private space in the artifact's database (follows them across devices).
// Anywhere else: this device's storage.
class BrainStore {
  constructor() { this.db = null; this.uid = null; this.last = {}; this.chain = Promise.resolve(); this.where = 'هذا الجهاز'; }
  async connect() {
    try {
      const c = globalThis.claude;
      if (!c?.use) return;
      const timeout = new Promise((r) => setTimeout(() => r(null), 10000));
      const [db, user] = await Promise.race([Promise.all([c.use('db'), c.use('user')]), timeout.then(() => [null, null])]);
      const id = db && user ? await user.id() : null;
      if (db && id) { this.db = db; this.uid = id; this.where = 'حسابك (يتزامن بين أجهزتك)'; }
    } catch { /* stay on this device */ }
  }
  ref(name) { return this.db.doc(`data/users/${this.uid}/${name}`); }
  split(brain) {
    const { agents, knowledge, ...core } = brain;
    const ed = agents.ExperienceDirector;
    const lean = { ...agents, ExperienceDirector: { ...ed, state: { ...ed.state, mem: {} } } };
    const docs = { core: { v: 2, ...core, agents: lean, knowledge: { ...knowledge, items: [] } }, memory: { mem: ed.state.mem || {} } };
    const items = knowledge.items;
    for (let i = 0; i * 300 < MAX_ITEMS; i++) docs[`book${i}`] = { items: items.slice(i * 300, (i + 1) * 300) };
    return docs;
  }
  join(docs) {
    if (!docs.core) return null;
    const b = docs.core;
    b.agents.ExperienceDirector.state.mem = docs.memory?.mem || {};
    b.knowledge.items = [];
    for (let i = 0; docs[`book${i}`]; i++) b.knowledge.items.push(...docs[`book${i}`].items);
    return b;
  }
  async load() {
    let local = null;
    try { local = JSON.parse(localStorage.getItem(STORE) || 'null'); } catch { /* none */ }
    if (!this.db) return local;
    try {
      const names = ['core', 'memory', ...Array.from({ length: Math.ceil(MAX_ITEMS / 300) }, (_, i) => `book${i}`)];
      const snaps = await Promise.all(names.map((n) => this.ref(n).get()));
      const docs = {};
      snaps.forEach((s, i) => { if (s.exists) { docs[names[i]] = s.data(); this.last[names[i]] = JSON.stringify(s.data()); } });
      const remote = this.join(JSON.parse(JSON.stringify(docs)));
      // keep whichever brain has learned more (e.g. it trained offline on this device)
      if (remote && (!local || (remote.knowledge?.xp || 0) >= (local.knowledge?.xp || 0))) return remote;
      return local;
    } catch { return local; }
  }
  save(brain) {
    try { localStorage.setItem(STORE, JSON.stringify(brain)); } catch { /* storage full or blocked */ }
    if (!this.db) return this.chain;
    const docs = this.split(brain);
    this.chain = this.chain.then(async () => {
      for (const [name, body] of Object.entries(docs)) {
        const s = JSON.stringify(body);
        if (this.last[name] === s) continue;   // write only what changed, one write at a time
        try { await this.ref(name).set(body); this.last[name] = s; } catch (e) {
          if (e?.code === 'quota_exceeded' || e?.code === 'invalid_argument' || e?.code === 'revoked') { this.db = null; this.where = 'هذا الجهاز'; return; }
        }
      }
    });
    return this.chain;
  }
}

// ------------------------------------------------------------ engine with the same API as server.py
export class LocalEngine {
  constructor() {
    this.events = []; this.seq = 0; this.status = 'stopped'; this.message = 'متوقف'; this.account = null; this.timer = null;
    this.mode = null; this.broker = null; this.dirty = false; this.trainBalance = null;
    this.store = new BrainStore();
    this.company = new Company(null, (k, d) => this.push(k, d));
    this.ready = this.init();
  }
  async init() {
    await this.store.connect();
    const saved = await this.store.load();
    this.company = new Company(saved, (k, d) => this.push(k, d));
  }
  saveBrain() { this.dirty = false; return this.store.save(this.company.dump()); }
  push(kind, data) { this.events.push({ seq: ++this.seq, kind, at: Date.now() / 1000, data }); if (this.events.length > 500) this.events.shift(); if (kind === 'knowledge' || kind === 'lesson') this.dirty = true; }
  log(msg, level = 'info') { this.push('system', { level, msg }); }

  async handle(method, path, body = {}) {
    await this.ready;
    const [route, q] = path.split('?');
    const qs = new URLSearchParams(q || '');
    if (route === 'state') return this.snapshot(Number(qs.get('since') || 0));
    if (route === 'knowledge') return this.knowledge(qs.get('agent') || '', qs.get('kind') || '', Number(qs.get('before') || 0), Number(qs.get('limit') || 200));
    if (route === 'accounts' && method === 'GET') return { accounts: [] };
    if (route === 'training/start') { await this.start(body.balance ?? 1000, body.speed ?? 10); return { ok: true }; }
    if (route === 'stop') { this.stop(); return { ok: true }; }
    throw new Error('ربط حسابات MT5 والتداول الحقيقي يشتغل بس من برنامج الكمبيوتر (ويندوز).');
  }

  // every data file, grouped into chunks (one year of every symbol) that are loaded one at a time
  async loadManifest() {
    if (this.files) return;
    let files = null;
    try { const r = await fetch('data/manifest.json', { cache: 'no-store' }); if (r.ok) files = await r.json(); } catch { /* fallback */ }
    this.files = (Array.isArray(files) && files.length ? files : DATA).map((f) => ({ ...f, chunk: String(f.chunk || f.from?.slice(0, 4) || '') }));
    this.chunks = [...new Set(this.files.map((f) => f.chunk))].sort();
  }
  // the firm already learned every bar of this file it can learn (a seen range covers it)
  learned(f) {
    if (!f.learn_from || !f.to) return false;
    const a = tms(f.learn_from), b = tms(f.to);
    return (this.company.seen[f.symbol] || []).some(([x, y]) => x <= a && b <= y);
  }
  async fetchRows(f) {
    const res = await fetch(f.url);
    if (!res.ok) throw new Error(`ما كدرت أحمّل بيانات السوق (${f.symbol} ${f.chunk})`);
    return parseCsv(await res.text());
  }
  // loads chunk k (with the previous chunk's last bars for warm-up) and builds its timeline
  async loadChunk(k) {
    const files = this.files.filter((f) => f.chunk === this.chunks[k]);
    const data = {}, starts = {};
    for (const f of files) {
      let tail = this.tails[f.symbol];
      if (!tail && k > 0) {
        const prev = this.files.find((x) => x.chunk === this.chunks[k - 1] && x.symbol === f.symbol);
        if (prev) tail = (await this.fetchRows(prev)).slice(-TAIL);
      }
      tail = tail || [];
      const last = tail.length ? tail[tail.length - 1].time : -Infinity;
      const rows = addIndicators(tail.concat((await this.fetchRows(f)).filter((r) => r.time > last)));
      data[f.symbol] = rows; starts[f.symbol] = tail.length ? tail.length : WARMUP;
      this.tails[f.symbol] = rows.slice(-TAIL).map(({ time, open, high, low, close }) => ({ time, open, high, low, close }));
    }
    this.data = data;
    this.timeline = [];
    for (const [sym, rows] of Object.entries(data)) for (let i = starts[sym]; i < rows.length; i++) this.timeline.push([rows[i].time, sym, i]);
    this.timeline.sort((x, y) => x[0] - y[0]);
    this.pos = 0;
    const co = this.company;
    const fresh = this.timeline.filter(([t, sym]) => !co.isSeen(sym, t)).length;
    if (this.timeline.length) {
      const d = (ms) => tstr(ms).slice(0, 10);
      const src = [...new Set(files.map((f) => f.source).filter(Boolean))].join(' + ');
      this.span = `${Object.keys(data).join(' + ')} ${d(this.timeline[0][0])} → ${d(this.timeline[this.timeline.length - 1][0])}${src ? ` (${src})` : ''}`;
    }
    return fresh;
  }
  // the next chunk that still has something to teach, loaded; false when everything was learned
  async nextChunk() {
    while (++this.chunk < this.chunks.length) {
      const files = this.files.filter((f) => f.chunk === this.chunks[this.chunk]);
      if (files.every((f) => this.learned(f))) { for (const f of files) delete this.tails[f.symbol]; continue; }
      this.message = `تحميل أسعار ${this.chunks[this.chunk]}...`;
      if (await this.loadChunk(this.chunk)) return true;
    }
    return false;
  }
  // with too little money even the smallest lot (0.01) risks more than the firm allows: say so
  smallMoneyNote(balance) {
    const L = CFG.leadership, notes = [];
    for (const [sym, rows] of Object.entries(this.data || {})) {
      const atr = rows.map((r) => r.atr).filter((x) => x > 0).sort((a, b) => a - b);
      if (!atr.length) continue;
      const sp = specFor(sym), slDist = CFG.trade.sl_atr * atr[atr.length >> 1];
      const need = (sp.volume_min * (slDist / sp.tick_size) * sp.tick_value) / 1.5 / (L.risk_per_trade_pct / 100);
      if (balance < need) notes.push(`${sym} ~${Math.ceil(need / 10) * 10}$`);
    }
    return notes.length ? `بهذا المبلغ أصغر صفقة (0.01 لوت) تخاطر أكثر من ${L.risk_per_trade_pct}% من الرصيد، فالشركة تتعلم من الصفقات الوهمية بس وما تفتح صفقات. أقل مبلغ تنفتح بيه صفقة: ${notes.join('، ')}.` : '';
  }

  async start(balance, speed) {
    if (this.timer || this.status === 'connecting') throw new Error('الشركة شغالة. وقّفها أول.');
    balance = Number(balance);
    if (!(balance >= 10 && balance <= 10000000)) throw new Error('المبلغ لازم يكون بين 10 و 10,000,000');
    this.status = 'connecting'; this.message = 'تحميل أسعار السوق الحقيقية...';
    try {
      await this.loadManifest();
      const co = this.company;
      co.pending.clear();
      co.risk.useAccount(`history:${Date.now()}`);
      this.broker = new SimBroker(balance);
      this.tails = {}; this.chunk = -1; this.done = 0;
      this.left = this.files.filter((f) => !this.learned(f)).reduce((n, f) => n + (f.bars || 0), 0);
      const more = await this.nextChunk();
      if (this.status !== 'connecting') return; // stopped while loading
      if (!more) {
        this.status = 'stopped';
        this.message = `الشركة تعلمت من كل البيانات الحقيقية اللي بالتطبيق (${this.files.map((f) => `${f.symbol} ${f.chunk}`).join('، ')}). خبرة جديدة تجي من الوضع الحي: برنامج الكمبيوتر أو الـ VPS.`;
        this.log(this.message, 'warn');
        return;
      }
    } catch (e) {
      this.status = 'error'; this.message = e.message; this.log(e.message, 'error');
      throw e;
    }
    this.mode = 'history'; this.status = 'running';
    this.trainBalance = balance;
    this.account = { login: 'TRAIN', server: 'تاريخ السوق الحقيقي', currency: 'USD', mode: 'history', balance, equity: balance, leverage: 0, name: 'تدريب' };
    const note = this.smallMoneyNote(balance);
    this.message = `تدريب على السوق الحقيقي: ${this.span} (${CFG.timeframe}) - رصيد وهمي ${balance.toLocaleString('en-US')}${note ? ' - ⚠️ ' + note : ''}`;
    this.log(`تدريب على السوق الحقيقي: ${this.span} (${CFG.timeframe}) - رصيد وهمي ${balance.toLocaleString('en-US')}`);
    if (note) this.log(note, 'warn');
    this.perTick = speed > 0 ? Math.max(1, Math.round(speed / 20)) : 60;
    const every = speed > 0 ? Math.max(16, 1000 / speed * this.perTick) : 16;
    this.lastSave = Date.now();
    this.timer = setInterval(() => this.step(this.perTick), every);
  }

  stop(msg) {
    if (this.timer) clearInterval(this.timer);
    this.timer = null; this.mode = null;
    this.company.pending.clear();
    this.saveBrain();
    this.status = 'stopped'; this.message = msg || `متوقف. اللي تعلمته الشركة محفوظ (${this.store.where}).`;
    this.log(this.message);
  }

  step(n) {
    if (this.loading || !this.timer) return;
    const co = this.company, br = this.broker;
    let learned = 0, t = null;
    while (learned < n && this.pos < this.timeline.length) {
      const [time, sym, i] = this.timeline[this.pos++];
      const rows = this.data[sym], row = rows[i], spec = specFor(sym);
      t = time;
      for (const [tk, pr, w] of br.setBar(sym, row, CFG.backtest.spread_points * spec.point)) co.onClose(tk, pr, w);
      co.updateShadows(sym, row);
      if (co.isSeen(sym, time)) continue;
      const [bid, ask] = br.quote(sym);
      co.decide({ symbol: sym, time, row, prev: rows[i - 1], bid, ask, spec, balance: br.balance, equity: br.equity,
        open_total: br.count(), open_symbol: br.count(sym), account_mode: 'history' }, br);
      learned++; this.done++;
    }
    if (t != null) {
      this.account = { login: 'TRAIN', server: 'تاريخ السوق الحقيقي', currency: 'USD', mode: 'history', balance: br.balance, equity: br.equity,
        leverage: 0, name: 'تدريب', bar_time: tstr(t), progress: r3(Math.min(1, this.done / Math.max(1, this.left))) };
    }
    if (this.pos >= this.timeline.length) { this.advance(); return; }
    if (this.dirty && Date.now() - this.lastSave > 20000) { this.lastSave = Date.now(); this.saveBrain(); }
  }

  // this year is done: save, then carry on with the next one without stopping
  async advance() {
    this.loading = true;
    this.saveBrain();
    try {
      if (!(await this.nextChunk())) {
        this.stop(`خلص التدريب: تعلموا من كل البيانات الحقيقية اللي بالتطبيق. الخبرة الجديدة تجي من الوضع الحي (برنامج الكمبيوتر أو الـ VPS).`);
        return;
      }
      if (!this.timer) return; // stopped while loading
      this.message = `تدريب على السوق الحقيقي: ${this.span} (${CFG.timeframe}) - رصيد وهمي ${this.trainBalance.toLocaleString('en-US')}`;
      this.log(`➡️ ${this.span}`);
    } catch (e) {
      this.stop(e.message);
    } finally {
      this.loading = false;
    }
  }

  knowledge(agent, kind, before, limit) {
    const b = this.company.book;
    const items = b.items.slice().reverse().filter((it) => (!agent || it.agent === agent) && (!kind || it.kind === kind) && (!before || it.n < before));
    const lim = clip(limit || 200, 1, 1000);
    return { level: b.level, xp: b.xp, counts: b.counts, items: items.slice(0, lim), more: items.length > lim };
  }

  snapshot(since) {
    const co = this.company;
    const syms = [...new Set(co.makers.flatMap((m) => Object.keys(m.state.perf || {})))];
    const symbols = syms.length ? syms : CFG.symbols;
    const base = (a) => ({ name: a.name, right: a.stats.right, wrong: a.stats.wrong, accuracy: a.accuracy });
    const per = (fn) => Object.fromEntries(symbols.map((s) => [s, fn(s)]));
    const [risk, session, exp, keeper] = co.leaders;
    const blocked = {};
    for (const [k, on] of Object.entries(session.state.blocked || {})) {
      if (!on) continue;
      const [s, h] = k.split(':');
      (blocked[s] ??= []).push(Number(h));
    }
    Object.values(blocked).forEach((a) => a.sort((x, y) => x - y));
    const rules = keeper.rules, b = co.book;
    return {
      engine: { status: this.status, mode: this.mode, message: this.message, mode_name: this.mode ? SOURCE.history : '', real: false, budget: null, train_balance: this.trainBalance,
        timeframe: CFG.timeframe, symbols: CFG.symbols, history_files: (this.files || DATA).map((d) => `${d.symbol} ${d.tf} ${d.chunk}`), local: true, brain_where: this.store.where },
      account: this.account,
      positions: this.broker ? this.broker.list() : [],
      ceo: co.ceo,
      floors: {
        makers: co.makers.map((m) => ({ ...base(m), trust: per((s) => m.weight(s)) })),
        reviewers: co.reviewers.map((r) => ({ ...base(r), start: r.init, min: r.lo, max: r.hi, limits: per((s) => r.limit(s)) })),
        leadership: [
          { ...base(risk), size: risk.state.mult, pause_until: risk.state.pause_until, losing_streak: risk.state.consec_losses },
          { ...base(session), blocked_hours: blocked },
          { ...base(exp), memory: Object.fromEntries(Object.entries(exp.state.mem || {}).map(([s, m]) => [s, m.length])), memory_needed: CFG.leadership.experience_min_memory },
          { ...base(keeper), rules: rules.sort((x, y) => x.sum_r - y.sum_r).slice(0, 30), rules_total: rules.length, setups_known: Object.keys(keeper.book()).length },
        ],
      },
      knowledge: { level: b.level, xp: b.xp, in_level: b.xp % XP_PER_LEVEL, per_level: XP_PER_LEVEL, counts: b.counts, recent: b.items.slice(-30).reverse() },
      track: Object.fromEntries(Object.entries(co.track).map(([m, r]) => [m, trackSummary(r)])),
      graduation: graduation(co.track),
      events: this.events.filter((e) => e.seq > since),
      seq: this.seq,
    };
  }
}
