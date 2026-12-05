// The whole firm running inside the browser (phone app / no Python server).
// A faithful port of firm/*.py: same floors, same votes, same learning rules.
// It trades a simulated market only - real MT5 trading needs the Windows PC version.

const CFG = {
  timeframe: 'M15', tfMinutes: 15, symbols: ['EURUSD', 'GBPUSD'],
  graduation: { min_trades: 50, min_profit_factor: 1.2, max_drawdown_r: 10.0 },
  trade: { sl_atr: 1.5, rr: 2.0, shadow_max_bars: 96, shadow_cooldown_bars: 4 },
  makers: { consensus: 'weighted', threshold: 0.3, min_agree: 2, trust_prior: 20, trust_strength: 2.0 },
  reviewers: { learning_rate: 0.05 },
  leadership: { risk_per_trade_pct: 1.0, max_daily_loss_pct: 3.0, max_drawdown_pct: 15.0, max_open_positions: 2,
    max_open_per_symbol: 1, pause_after_losses: 4, pause_bars: 16, session_min_samples: 12, experience_k: 15,
    experience_min_memory: 40, experience_min_r: -0.05 },
  backtest: { initial_balance: 1000, spread_points: 15, point: 0.00001, tick_size: 0.00001, tick_value: 1.0,
    volume_min: 0.01, volume_max: 100, volume_step: 0.01 },
};
const SIM = { EURUSD: [1.10, 11], GBPUSD: [1.27, 23] };
const WARMUP = 210;
const STORE = 'trading-firm-brain-v1';
const FEATURES = ['trend', 'rsi', 'adx', 'vol', 'mom', 'score', 'body'];

const fnum = (x, d = 0) => (Number.isFinite(x) ? x : d);
const clip = (x, a, b) => Math.max(a, Math.min(b, x));
const r3 = (x) => Math.round(x * 1000) / 1000;
const tstr = (ms) => new Date(ms).toISOString().slice(0, 19).replace('T', ' ');
const uid = () => Math.random().toString(16).slice(2, 12).padEnd(10, '0');

// ------------------------------------------------------------ market data
function rng(seed) {
  let a = seed >>> 0;
  const u = () => { a += 0x6D2B79F5; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const n = () => Math.sqrt(-2 * Math.log(u() || 1e-12)) * Math.cos(2 * Math.PI * u());
  return { u, n };
}

function synthetic(n, seed, start) {
  const R = rng(seed);
  const drift = new Float64Array(n);
  for (let i = 0; i < n;) {
    const len = 150 + Math.floor(R.u() * 750);
    const d = [-1, 0, 0, 1][Math.floor(R.u() * 4)] * (0.00002 + R.u() * 0.00006);
    for (let j = i; j < Math.min(n, i + len); j++) drift[j] = d;
    i += len;
  }
  const bars = [];
  let close = start, prev = start;
  const t0 = Date.UTC(2024, 0, 1);
  for (let i = 0; i < n; i++) {
    const vol = 0.0006 * (1 + 0.5 * Math.sin((i / 96) * 2 * Math.PI)) * (0.7 + R.u() * 0.6);
    close += drift[i] + R.n() * vol * 0.5;
    const open = i ? prev : close;
    const high = Math.max(open, close) + Math.abs(R.n()) * vol * 0.4;
    const low = Math.min(open, close) - Math.abs(R.n()) * vol * 0.4;
    const time = t0 + i * 15 * 60000;
    const dow = new Date(time).getUTCDay();
    if (dow >= 1 && dow <= 5) bars.push({ time, open, high, low, close });
    prev = close;
  }
  return bars;
}

// ------------------------------------------------------------ indicators (causal)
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

class RiskOfficer extends Agent {
  constructor() { super('RiskOfficer'); Object.assign(this.state, { mult: 1, consec_losses: 0, pause_until: '', peak: 0, day: '', day_start: 0 }); }
  review(ctx) {
    const L = CFG.leadership, s = this.state, day = tstr(ctx.time).slice(0, 10), no = (reason) => ({ agent: this.name, approve: false, reason, metric: null, learnable: false });
    if (s.day !== day) { s.day = day; s.day_start = ctx.balance; }
    s.peak = Math.max(s.peak, ctx.equity);
    if (s.pause_until && ctx.time < Date.parse(s.pause_until.replace(' ', 'T') + 'Z')) return no(`cooling off after losses until ${s.pause_until}`);
    if (s.day_start > 0) { const dl = ((s.day_start - ctx.equity) / s.day_start) * 100; if (dl >= L.max_daily_loss_pct) return no(`daily loss ${dl.toFixed(1)}% hit limit`); }
    if (s.peak > 0) { const dd = ((s.peak - ctx.equity) / s.peak) * 100; if (dd >= L.max_drawdown_pct) return no(`drawdown ${dd.toFixed(1)}% - firm halted, review needed`); }
    if (ctx.open_symbol >= L.max_open_per_symbol) return no('already in a trade on this symbol');
    if (ctx.open_total >= L.max_open_positions) return no('max open positions reached');
    return { agent: this.name, approve: true, reason: `risk OK, size x${s.mult.toFixed(2)}`, metric: null, learnable: false };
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

class SessionManager extends Agent {
  constructor() { super('SessionManager'); }
  cell(sym, h) { this.state.hours ??= {}; this.state.hours[sym] ??= {}; return (this.state.hours[sym][h] ??= [0, 0]); }
  review(ctx, p) {
    const [n, t] = this.cell(ctx.symbol, p.hour), need = CFG.leadership.session_min_samples, hh = String(p.hour).padStart(2, '0');
    if (n < need) return { agent: this.name, approve: true, reason: `hour ${hh}: still learning (${n}/${need})`, metric: null, learnable: false };
    const avg = t / n;
    return { agent: this.name, approve: avg >= 0, reason: `hour ${hh}: avg ${avg >= 0 ? '+' : ''}${avg.toFixed(2)}R over ${n} ideas`, metric: r3(avg), learnable: true };
  }
  learn(p, op, R) {
    if (op.learnable) this.score(op.approve === R > 0);
    const c = this.cell(p.symbol, p.hour), before = c[0] ? c[1] / c[0] : 0;
    c[0] += 1; c[1] += R;
    const after = c[1] / c[0];
    if (c[0] >= CFG.leadership.session_min_samples && (before >= 0) !== (after >= 0)) {
      return `SessionManager hour ${String(p.hour).padStart(2, '0')} now ${after >= 0 ? 'OPEN' : 'BLOCKED'} (${after.toFixed(2)}R)`;
    }
    return null;
  }
}

class ExperienceDirector extends Agent {
  constructor() { super('ExperienceDirector'); }
  mem(s) { this.state.mem ??= {}; return (this.state.mem[s] ??= []); }
  review(ctx, p) {
    const L = CFG.leadership, mem = this.mem(ctx.symbol);
    if (mem.length < L.experience_min_memory) return { agent: this.name, approve: true, reason: `memory ${mem.length}/${L.experience_min_memory} - still learning`, metric: null, learnable: false };
    const k = FEATURES.length, mu = new Array(k).fill(0), sd = new Array(k).fill(0);
    for (const m of mem) for (let j = 0; j < k; j++) mu[j] += m[j] / mem.length;
    for (const m of mem) for (let j = 0; j < k; j++) sd[j] += (m[j] - mu[j]) ** 2 / mem.length;
    for (let j = 0; j < k; j++) sd[j] = Math.sqrt(sd[j]) || 1;
    const x = FEATURES.map((f) => p.features[f]);
    const near = mem.map((m) => [Math.hypot(...x.map((v, j) => (m[j] - v) / sd[j])), m[k]])
      .sort((a, b) => a[0] - b[0]).slice(0, Math.min(L.experience_k, mem.length)).map((z) => z[1]);
    const avg = near.reduce((a, b) => a + b, 0) / near.length, wins = near.filter((r) => r > 0).length / near.length;
    return { agent: this.name, approve: avg >= L.experience_min_r, reason: `${near.length} similar past setups: avg ${avg >= 0 ? '+' : ''}${avg.toFixed(2)}R, win ${Math.round(wins * 100)}%`, metric: r3(avg), learnable: true };
  }
  learn(p, op, R) {
    if (op.learnable) this.score(op.approve === R > 0);
    const mem = this.mem(p.symbol);
    mem.push([...FEATURES.map((f) => Math.round(p.features[f] * 1e4) / 1e4), r3(R)]);
    if (mem.length > 3000) mem.splice(0, mem.length - 3000);
    return mem.length === CFG.leadership.experience_min_memory ? `ExperienceDirector now has enough memory for ${p.symbol} and starts judging` : null;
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

function graduation(recs) {
  const g = CFG.graduation, s = trackSummary(recs), pf = s.profit_factor ?? Infinity;
  const checks = [
    { ok: s.trades >= g.min_trades, text: `demo trades ${s.trades}/${g.min_trades}` },
    { ok: pf >= g.min_profit_factor, text: `profit factor ${s.trades ? (s.profit_factor ?? Infinity).toFixed(2) : '0.00'} (need ${g.min_profit_factor})` },
    { ok: s.max_dd_r <= g.max_drawdown_r, text: `max drawdown ${s.max_dd_r.toFixed(1)}R (max ${g.max_drawdown_r})` },
  ];
  if (!s.trades) checks[1].ok = false;
  return { ok: checks.every((c) => c.ok), checks, need: g };
}

// ------------------------------------------------------------ simulated broker
class SimBroker {
  constructor(spec, balance) { Object.assign(this, { spec, balance, equity: balance, positions: new Map(), next: 1, last: {} }); }
  pnl(p, px) { return ((p.dir * (px - p.entry)) / this.spec.tick_size) * this.spec.tick_value * p.volume; }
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
    this.makers = MAKERS(); this.reviewers = REVIEWERS(); this.leaders = [new RiskOfficer(), new SessionManager(), new ExperienceDirector()];
    this.by = Object.fromEntries(this.agents.map((a) => [a.name, a]));
    for (const a of this.agents) a.load(saved?.agents?.[a.name]);
    this.track = saved?.track || {};
    this.ceo = saved?.ceo || { proposals: 0, approved: 0, rejected: 0 };
    this.pending = new Map(); this.shadows = []; this.lastIdea = {};
  }
  get agents() { return [...this.makers, ...this.reviewers, ...this.leaders]; }
  dump() { return { agents: Object.fromEntries(this.agents.map((a) => [a.name, a.dump()])), track: this.track, ceo: this.ceo }; }

  decide(ctx, broker) {
    const votes = this.makers.map((m) => m.vote(ctx));
    const [dir, score, why] = floorDecision(votes);
    this.emit('scan', { symbol: ctx.symbol, time: tstr(ctx.time), score: r3(score), votes: votes.map((v) => ({ agent: v.agent, direction: v.direction })) });
    const atr = fnum(ctx.row.atr);
    if (!dir || atr <= 0) return;
    const t = CFG.trade, r = ctx.row, slDist = t.sl_atr * atr, entry = dir > 0 ? ctx.ask : ctx.bid;
    const p = { id: uid(), symbol: ctx.symbol, time: tstr(ctx.time), direction: dir, score, entry, sl: entry - dir * slDist,
      tp: entry + dir * t.rr * slDist, sl_dist: slDist, spread: ctx.ask - ctx.bid, hour: new Date(ctx.time).getUTCHours(),
      account_mode: 'simulation', votes, reviews: [], leaders: [], approved: false, verdict: '', volume: 0, risk_money: 0, ticket: null,
      features: { trend: dir * fnum(r.dist200), rsi: dir > 0 ? fnum(r.rsi, 50) : 100 - fnum(r.rsi, 50), adx: fnum(r.adx),
        vol: fnum(r.atr_rank, 0.5), mom: dir * fnum(r.macd_atr), score: Math.abs(score), body: dir * fnum(r.body) } };
    p.reviews = this.reviewers.map((x) => x.review(ctx, p));
    p.leaders = this.leaders.map((x) => x.review(ctx, p));
    const blockers = [...p.reviews, ...p.leaders].filter((o) => !o.approve);
    if (blockers.length) p.verdict = 'REJECTED by ' + blockers.map((o) => `${o.agent} (${o.reason})`).join(', ');
    else {
      const risk = (ctx.balance * CFG.leadership.risk_per_trade_pct) / 100 * this.by.RiskOfficer.state.mult;
      const [vol, real] = lotSize(ctx.spec, slDist, risk);
      if (vol == null) p.verdict = `REJECTED by CEO (minimum lot risks more than ${risk.toFixed(2)})`;
      else {
        Object.assign(p, { approved: true, volume: vol, risk_money: real, verdict: `APPROVED by CEO - all ${blockers.length + p.reviews.length + p.leaders.length} agents agree, ${vol} lots, risk ${real.toFixed(2)}` });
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
      if (p.symbol !== sym || bar.time <= Date.parse(p.time.replace(' ', 'T') + 'Z')) return true;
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
    (this.track.simulation ??= []).push({ r: r3(R), profit: Math.round(profit * 100) / 100, time: tstr(when), symbol: p.symbol });
    this.learn(p, R, true, when, Math.round(profit * 100) / 100);
  }

  learn(p, R, real, when, profit) {
    const ch = [];
    for (const v of p.votes) ch.push([v.agent, this.by[v.agent].learn(p.symbol, v, p.direction, R)]);
    for (const o of p.reviews) ch.push([o.agent, this.by[o.agent].learn(p.symbol, o, R)]);
    for (const o of p.leaders) ch.push([o.agent, this.by[o.agent].learn(p, o, R, real, when)]);
    this.emit('lesson', { id: p.id, symbol: p.symbol, side: p.direction > 0 ? 'BUY' : 'SELL', kind: real ? 'REAL' : 'SHADOW',
      r: r3(R), profit, time: tstr(when), changes: ch.filter(([, m]) => m).map(([agent, text]) => ({ agent, text })) });
  }
}

// ------------------------------------------------------------ engine with the same API as server.py
export class LocalEngine {
  constructor() {
    this.events = []; this.seq = 0; this.status = 'stopped'; this.message = 'متوقف'; this.account = null; this.timer = null;
    this.company = new Company(this.loadBrain(), (k, d) => this.push(k, d));
  }
  loadBrain() { try { return JSON.parse(localStorage.getItem(STORE) || 'null'); } catch { return null; } }
  saveBrain() { try { localStorage.setItem(STORE, JSON.stringify(this.company.dump())); } catch { /* storage unavailable */ } }
  push(kind, data) { this.events.push({ seq: ++this.seq, kind, at: Date.now() / 1000, data }); if (this.events.length > 500) this.events.shift(); }
  log(msg, level = 'info') { this.push('system', { level, msg }); }

  async handle(method, path, body = {}) {
    const [route, q] = path.split('?');
    if (route === 'state') return this.snapshot(Number(new URLSearchParams(q).get('since') || 0));
    if (route === 'accounts' && method === 'GET') return { accounts: [] };
    if (route === 'simulation/start') { this.start(body.speed || 3, !!body.fresh); return { ok: true }; }
    if (route === 'stop') { this.stop(); return { ok: true }; }
    throw new Error('ربط حسابات MT5 والتداول الحقيقي يشتغل بس من برنامج الكمبيوتر (ويندوز).');
  }

  newMarket() {
    const seed = Math.floor(Math.random() * 1e6);
    this.data = Object.fromEntries(Object.entries(SIM).map(([s, [px, k]]) => [s, addIndicators(synthetic(12000, seed + k, px))]));
    this.n = Math.min(...Object.values(this.data).map((d) => d.length));
    this.i = WARMUP;
  }

  start(speed, fresh) {
    if (this.timer) throw new Error('الشركة شغالة. وقّفها أول.');
    if (fresh) { try { localStorage.removeItem(STORE); } catch { /* ignore */ } }
    this.company = new Company(fresh ? null : this.loadBrain(), (k, d) => this.push(k, d));
    const b = CFG.backtest;
    this.spec = { tick_size: b.tick_size, tick_value: b.tick_value, volume_min: b.volume_min, volume_max: b.volume_max, volume_step: b.volume_step };
    this.broker = new SimBroker(this.spec, b.initial_balance);
    this.newMarket();
    this.status = 'running';
    this.message = `محاكاة على الموبايل: ${Object.keys(SIM).join(', ')} - ${speed} شمعة بالثانية`;
    this.log(this.message);
    this.steps = 0;
    this.timer = setInterval(() => this.step(), 1000 / Math.max(0.2, speed));
  }

  stop() {
    if (this.timer) clearInterval(this.timer);
    this.timer = null; this.saveBrain();
    this.status = 'stopped'; this.message = 'متوقف. اللي تعلمته الشركة محفوظ بهذا الجهاز.';
    this.log(this.message);
  }

  step() {
    if (this.i >= this.n) { this.newMarket(); this.log('سوق جديد - الشركة تكمل بنفس اللي تعلمته.'); }
    const co = this.company, br = this.broker, spread = CFG.backtest.spread_points * CFG.backtest.point;
    let row;
    for (const [sym, rows] of Object.entries(this.data)) {
      row = rows[this.i];
      for (const [t, pr, w] of br.setBar(sym, row, spread)) co.onClose(t, pr, w);
      co.updateShadows(sym, row);
      const [bid, ask] = br.quote(sym);
      co.decide({ symbol: sym, time: row.time, row, prev: rows[this.i - 1], bid, ask, spec: this.spec, balance: br.balance,
        equity: br.equity, open_total: br.count(), open_symbol: br.count(sym) }, br);
    }
    this.i += 1;
    this.account = { login: 'SIM', server: 'Simulation', currency: 'USD', mode: 'simulation', balance: br.balance, equity: br.equity, leverage: 500, name: 'محاكاة', bar_time: tstr(row.time) };
    if (++this.steps % 25 === 0) this.saveBrain();
  }

  snapshot(since) {
    const co = this.company;
    const syms = [...new Set(co.makers.flatMap((m) => Object.keys(m.state.perf || {})))];
    const symbols = syms.length ? syms : CFG.symbols;
    const base = (a) => ({ name: a.name, right: a.stats.right, wrong: a.stats.wrong, accuracy: a.accuracy });
    const per = (fn) => Object.fromEntries(symbols.map((s) => [s, fn(s)]));
    const L = co.leaders, need = CFG.leadership.session_min_samples;
    return {
      engine: { status: this.status, mode: this.timer ? 'simulation' : null, message: this.message, timeframe: CFG.timeframe, symbols: CFG.symbols, allow_real_money: false, local: true },
      account: this.account,
      positions: this.broker ? this.broker.list() : [],
      ceo: co.ceo,
      floors: {
        makers: co.makers.map((m) => ({ ...base(m), trust: per((s) => m.weight(s)) })),
        reviewers: co.reviewers.map((r) => ({ ...base(r), start: r.init, min: r.lo, max: r.hi, limits: per((s) => r.limit(s)) })),
        leadership: [
          { ...base(L[0]), size: L[0].state.mult, pause_until: L[0].state.pause_until, losing_streak: L[0].state.consec_losses },
          { ...base(L[1]), blocked_hours: Object.fromEntries(Object.entries(L[1].state.hours || {}).map(([s, hs]) => [s,
            Object.entries(hs).filter(([, [n, t]]) => n >= need && t / n < 0).map(([h]) => Number(h)).sort((a, b) => a - b)])) },
          { ...base(L[2]), memory: Object.fromEntries(Object.entries(L[2].state.mem || {}).map(([s, m]) => [s, m.length])), memory_needed: CFG.leadership.experience_min_memory },
        ],
      },
      track: Object.fromEntries(Object.entries(co.track).map(([m, r]) => [m, trackSummary(r)])),
      graduation: graduation(co.track.demo || []),
      events: this.events.filter((e) => e.seq > since),
      seq: this.seq,
    };
  }
}
