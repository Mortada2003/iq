// The 3D building: 4 glass floors, a robot at a desk for every agent, and animations
// that show each idea climbing the floors (or dying where it was vetoed).
import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from './vendor/CSS2DRenderer.js';

export const COLORS = {
  idle: 0x38bdf8, buy: 0x22c55e, sell: 0xef4444, ok: 0x4ade80, veto: 0xf43f5e,
  against: 0xf59e0b, learn: 0xa78bfa, gold: 0xfacc15, dim: 0x334155,
};

export const FLOORS = [
  { key: 'makers', label: '1 · MAKERS', ar: 'الصنّاع', agents: ['TrendMaker', 'MomentumMaker', 'ReversalMaker', 'BreakoutMaker', 'BandMaker'] },
  { key: 'reviewers', label: '2 · REVIEWERS', ar: 'المراجعين', agents: ['TrendGuard', 'VolatilityGuard', 'ChaseGuard', 'CostGuard', 'ExhaustionGuard'] },
  { key: 'leadership', label: '3 · LEADERSHIP', ar: 'القيادة', agents: ['RiskOfficer', 'SessionManager', 'ExperienceDirector', 'MistakeKeeper'] },
  { key: 'ceo', label: '4 · CEO', ar: 'المدير التنفيذي', agents: ['CEO'] },
];

const W = 14, D = 8, H = 3.2;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function glowTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  const grd = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grd.addColorStop(0, 'rgba(255,255,255,1)');
  grd.addColorStop(0.25, 'rgba(255,255,255,.55)');
  grd.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grd;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

export class Building {
  constructor(container, { onSelect, nameOf }) {
    this.container = container;
    this.onSelect = onSelect;
    this.nameOf = nameOf;
    this.agents = {};
    this.floorNeon = [];
    this.tweens = [];
    this.queue = [];
    this.playing = false;
    this.clickable = [];
    this.slabMats = [];
    this.idle = COLORS.idle;
    this.real = false;
    this.glowTex = glowTexture();
    this._init();
    this._build();
    this._loop();
  }

  // ------------------------------------------------------------ setup
  _init() {
    const r = this.renderer = new THREE.WebGLRenderer({ antialias: true });
    r.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.container.appendChild(r.domElement);
    this.labels = new CSS2DRenderer();
    this.labels.domElement.className = 'labels';
    this.container.appendChild(this.labels.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x0a0e1a);
    this.scene.fog = new THREE.Fog(0x0a0e1a, 38, 80);
    this.camera = new THREE.PerspectiveCamera(42, 1, 0.1, 300);
    this.camera.position.set(19, 14, 22);
    const c = this.controls = new OrbitControls(this.camera, r.domElement);
    c.target.set(0, 5.2, 0);
    c.enableDamping = true;
    c.autoRotate = true;
    c.autoRotateSpeed = 0.35;
    c.minDistance = 8;
    c.maxDistance = 55;
    c.maxPolarAngle = Math.PI * 0.53;
    r.domElement.addEventListener('pointerdown', () => { c.autoRotate = false; });

    this.scene.add(new THREE.HemisphereLight(0x8fb4ff, 0x0a0a20, 0.9));
    const sun = new THREE.DirectionalLight(0xbcd2ff, 1.1);
    sun.position.set(10, 25, 15);
    this.scene.add(sun);
    const under = this.under = new THREE.PointLight(0x2563eb, 40, 40);
    under.position.set(0, 1, 6);
    this.scene.add(under);

    const grid = this.grid = new THREE.GridHelper(80, 40, 0x1e3a8a, 0x111a3a);
    grid.position.y = -0.2;
    grid.material.transparent = true;
    grid.material.opacity = 0.35;
    this.scene.add(grid);

    const resize = () => {
      const w = this.container.clientWidth, h = this.container.clientHeight;
      r.setSize(w, h);
      this.labels.setSize(w, h);
      this.camera.aspect = w / h;
      this.camera.updateProjectionMatrix();
      // keep the whole building in view on tall/narrow (phone) screens: widen the lens
      const aspect = w / h;
      const fit = Math.max(1, 1.3 / aspect);
      this.camera.fov = Math.min(80, 2 * Math.atan(Math.tan((42 * Math.PI) / 360) * fit) * 180 / Math.PI);
      this.camera.updateProjectionMatrix();
      this.container.classList.toggle('narrow', aspect < 0.8);
    };
    this.resizer = new ResizeObserver(resize); // also follows the phone's bottom sheet opening/closing
    this.resizer.observe(this.container);
    resize();

    // click a robot to select it
    const ray = new THREE.Raycaster(), p = new THREE.Vector2();
    let down = null;
    r.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
    r.domElement.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
      const rect = r.domElement.getBoundingClientRect();
      p.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
      ray.setFromCamera(p, this.camera);
      const hit = ray.intersectObjects(this.clickable, false)[0];
      if (hit) this.onSelect(hit.object.userData.agent);
    });
  }

  _neon(w, d, y, color = COLORS.idle) {
    const mat = new THREE.MeshBasicMaterial({ color });
    const g = new THREE.Group();
    const t = 0.07;
    [[w, t, t, 0, d / 2], [w, t, t, 0, -d / 2], [t, t, d, w / 2, 0], [t, t, d, -w / 2, 0]].forEach(([a, b, c, x, z]) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(a, b, c), mat);
      m.position.set(x, y, z);
      g.add(m);
    });
    return { group: g, mat };
  }

  _slab(y, w, d) {
    const g = new THREE.Group();
    const slabMat = new THREE.MeshStandardMaterial({
      color: 0x1b2070, emissive: 0x0c1050, metalness: 0.3, roughness: 0.55, transparent: true, opacity: 0.88 });
    this.slabMats.push(slabMat);
    const slab = new THREE.Mesh(new THREE.BoxGeometry(w, 0.16, d), slabMat);
    slab.position.y = y;
    g.add(slab);
    const neon = this._neon(w, d, y + 0.08);
    g.add(neon.group);
    this.scene.add(g);
    return neon;
  }

  _pillars(y0, y1, w, d, cols = 4) {
    const mat = new THREE.MeshStandardMaterial({ color: 0x0f1535, metalness: 0.6, roughness: 0.4 });
    const geo = new THREE.CylinderGeometry(0.06, 0.06, y1 - y0, 8);
    for (let i = 0; i < cols; i++) {
      const x = -w / 2 + 0.3 + i * (w - 0.6) / (cols - 1);
      for (const z of [-d / 2 + 0.3, d / 2 - 0.3]) {
        const m = new THREE.Mesh(geo, mat);
        m.position.set(x, (y0 + y1) / 2, z);
        this.scene.add(m);
      }
    }
  }

  _build() {
    FLOORS.forEach((f, i) => {
      const y = i * H;
      this.floorNeon.push(this._slab(y, W, D));
      if (i < 3) this._pillars(y, y + H, W, D, 5);
      const n = f.agents.length;
      f.agents.forEach((name, j) => {
        const x = n === 1 ? 0 : -W / 2 + 1.7 + j * (W - 3.4) / (n - 1);
        this._agent(name, x, y, f.key === 'ceo');
      });
      const el = document.createElement('div');
      el.className = 'floor-label';
      el.innerHTML = `${f.label}<small>${f.ar}</small>`;
      const lab = new CSS2DObject(el);
      lab.position.set(W / 2 + 2.2, y + 1.3, 0);
      this.scene.add(lab);
    });
    // CEO canopy roof
    const top = 3 * H;
    this._pillars(top, top + 2.6, 9, 5, 4);
    this.roof = this._slab(top + 2.6, 9, 5);

    // the travelling "idea" orb
    const orbMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    this.orb = new THREE.Mesh(new THREE.SphereGeometry(0.22, 24, 24), orbMat);
    this.orbGlow = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, color: 0xffffff,
      blending: THREE.AdditiveBlending, transparent: true, depthWrite: false }));
    this.orbGlow.scale.set(2.2, 2.2, 1);
    this.orb.add(this.orbGlow);
    this.orb.visible = false;
    this.scene.add(this.orb);

    // selection ring
    this.ring = new THREE.Mesh(new THREE.RingGeometry(0.85, 1.0, 48),
      new THREE.MeshBasicMaterial({ color: COLORS.gold, side: THREE.DoubleSide, transparent: true, opacity: 0.9 }));
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.visible = false;
    this.scene.add(this.ring);
  }

  _agent(name, x, y, isCEO) {
    const g = new THREE.Group();
    g.position.set(x, y + 0.08, 0.4);
    const deskMat = new THREE.MeshStandardMaterial({ color: isCEO ? 0x3b2f1a : 0x8c95bd, metalness: 0.2, roughness: 0.6 });
    const desk = new THREE.Mesh(new THREE.BoxGeometry(isCEO ? 2 : 1.5, 0.07, 0.8), deskMat);
    desk.position.y = 0.75;
    g.add(desk);
    for (const sx of [-1, 1]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.75, 0.7), deskMat);
      leg.position.set(sx * (isCEO ? 0.95 : 0.7), 0.375, 0);
      g.add(leg);
    }
    const screenMat = new THREE.MeshStandardMaterial({ color: 0x050816, emissive: isCEO ? COLORS.gold : 0x0b2a4a,
      emissiveIntensity: isCEO ? 0.9 : 0.6 });
    const screen = new THREE.Mesh(new THREE.BoxGeometry(isCEO ? 1.2 : 0.95, isCEO ? 0.75 : 0.55, 0.05), screenMat);
    screen.position.set(0, isCEO ? 1.2 : 1.08, 0.18);
    g.add(screen);

    const botMat = new THREE.MeshStandardMaterial({ color: isCEO ? 0xe7d7a8 : 0xc9d3ea, metalness: 0.5, roughness: 0.35 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.55, 0.35), botMat);
    body.position.set(0, 1.05, -0.45);
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.44, 0.38, 0.38), botMat);
    head.position.set(0, 1.58, -0.45);
    const visorMat = new THREE.MeshBasicMaterial({ color: COLORS.idle });
    const visor = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.08, 0.02), visorMat);
    visor.position.set(0, 1.6, -0.25);
    const lamp = new THREE.Mesh(new THREE.SphereGeometry(0.06, 12, 12), visorMat);
    lamp.position.set(0, 1.86, -0.45);
    const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.glowTex, color: COLORS.idle,
      blending: THREE.AdditiveBlending, transparent: true, opacity: 0.0, depthWrite: false }));
    glow.position.set(0, 1.55, -0.3);
    glow.scale.set(2.4, 2.4, 1);
    g.add(body, head, visor, lamp, glow);
    [body, head, screen, desk].forEach((m) => { m.userData.agent = name; this.clickable.push(m); });

    const el = document.createElement('div');
    el.className = 'agent-label';
    el.innerHTML = `<b>${this.nameOf(name)}</b><span class="v"></span>`;
    el.addEventListener('click', () => this.onSelect(name));
    const lab = new CSS2DObject(el);
    lab.position.set(0, 2.25, -0.45);
    g.add(lab);

    this.scene.add(g);
    this.agents[name] = { group: g, head, visorMat, screenMat, glow, el, isCEO, base: isCEO ? COLORS.gold : COLORS.idle,
      pulse: null, bob: Math.random() * 6 };
    visorMat.color.setHex(this.agents[name].base);
  }

  // ------------------------------------------------------------ public API
  setLabel(name, text) {
    const a = this.agents[name];
    if (a) a.el.querySelector('.v').textContent = text;
  }

  // Real money: the whole company turns gold, so it is obvious that real trades are happening.
  setTheme(real) {
    if (this.real === real) return;
    this.real = real;
    this.idle = real ? COLORS.gold : COLORS.idle;
    const bg = real ? 0x160f02 : 0x0a0e1a;
    this.scene.background.setHex(bg);
    this.scene.fog.color.setHex(bg);
    this.under.color.setHex(real ? 0xf59e0b : 0x2563eb);
    this.grid.material.color.setHex(real ? 0x5c3d06 : 0x1e3a8a);
    [...this.floorNeon, this.roof].forEach((n) => n.mat.color.setHex(this.idle));
    this.slabMats.forEach((m) => { m.color.setHex(real ? 0x6b4508 : 0x1b2070); m.emissive.setHex(real ? 0x3d2503 : 0x0c1050); });
    Object.values(this.agents).forEach((a) => { if (!a.isCEO) a.base = real ? 0xfbbf24 : COLORS.idle; });
  }

  // A new piece of knowledge: +1 XP over the agent who learned it.
  xp(name, text = '+1 XP') {
    this.flash(name, COLORS.learn, 1600, 0.8);
    this.floatTag(name === 'CEO' || this.agents[name] ? name : 'CEO', text, '#e9d5ff');
  }

  levelUp() {
    FLOORS.forEach((_, i) => setTimeout(() => this.floorFlash(i, COLORS.learn, 1400), i * 180));
    setTimeout(() => this.floorFlash(4, COLORS.gold, 1800), 4 * 180);
    Object.keys(this.agents).forEach((n) => this.flash(n, COLORS.learn, 2200, 1));
  }

  select(name) {
    Object.entries(this.agents).forEach(([n, a]) => a.el.classList.toggle('sel', n === name));
    const a = this.agents[name];
    if (!a) { this.ring.visible = false; return; }
    const p = a.group.position;
    this.ring.position.set(p.x, p.y + 0.03, p.z - 0.2);
    this.ring.visible = true;
  }

  flash(name, color, ms = 1800, strength = 1) {
    const a = this.agents[name];
    if (a) a.pulse = { color: new THREE.Color(color), t0: performance.now(), ms, strength };
  }

  floorFlash(i, color, ms = 1500) {
    const neon = i === 4 ? this.roof : this.floorNeon[i];
    const from = new THREE.Color(color), to = new THREE.Color(this.idle);
    this._tween(ms, (k) => neon.mat.color.copy(from).lerp(to, k));
  }

  floatTag(name, text, color = '#c4b5fd') {
    const a = this.agents[name];
    if (!a) return;
    const el = document.createElement('div');
    el.className = 'float-tag';
    el.style.color = color;
    el.textContent = text;
    const obj = new CSS2DObject(el);
    obj.position.set(0, 2.6, -0.45);
    a.group.add(obj);
    this._tween(1600, (k) => { obj.position.y = 2.6 + k * 1.1; el.style.opacity = String(1 - k); },
      () => { a.group.remove(obj); el.remove(); });
  }

  scan(votes) {
    for (const v of votes) {
      if (v.direction) this.flash(v.agent, v.direction > 0 ? COLORS.buy : COLORS.sell, 700, 0.35);
    }
  }

  lesson(ev) {
    const strong = ev.kind === 'REAL';
    for (const c of ev.changes) {
      this.flash(c.agent, COLORS.learn, strong ? 2200 : 1200, strong ? 1 : 0.5);
      if (strong) this.floatTag(c.agent, '📘 تعلّم');
    }
    if (strong) this.floatTag('CEO', `${ev.r > 0 ? '+' : ''}${ev.r.toFixed(2)}R`, ev.r > 0 ? '#86efac' : '#fca5a5');
  }

  /** Queue an idea's trip up the building. onStage(floorKey, state) drives the 2D pipeline overlay. */
  decision(p, onStage) {
    this.queue.push([p, onStage]);
    while (this.queue.length > 4) {
      const i = this.queue.findIndex(([q]) => !q.approved);
      this.queue.splice(i >= 0 ? i : 0, 1);
    }
    if (!this.playing) this._play();
  }

  // ------------------------------------------------------------ animation internals
  async _play() {
    this.playing = true;
    while (this.queue.length) {
      const [p, onStage] = this.queue.shift();
      await this._trip(p, onStage);
    }
    this.playing = false;
  }

  _floorCenter(i) { return new THREE.Vector3(0, i * H + 2.1, 1.6); }

  _moveOrb(to, ms) {
    const from = this.orb.position.clone();
    return new Promise((res) => this._tween(ms, (k) => {
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      this.orb.position.lerpVectors(from, to, e);
    }, res));
  }

  _orbColor(c) { this.orb.material.color.setHex(c); this.orbGlow.material.color.setHex(c); }

  async _burst(color) {
    this._orbColor(color);
    await new Promise((res) => this._tween(600, (k) => {
      const s = 1 + k * 3;
      this.orbGlow.scale.set(2.2 * s, 2.2 * s, 1);
      this.orbGlow.material.opacity = 1 - k;
      this.orb.scale.setScalar(1 - k);
    }, res));
    this.orb.visible = false;
    this.orb.scale.setScalar(1);
    this.orbGlow.scale.set(2.2, 2.2, 1);
    this.orbGlow.material.opacity = 1;
  }

  async _trip(p, onStage) {
    const dirColor = p.direction > 0 ? COLORS.buy : COLORS.sell;
    onStage('start', p);
    // floor 1: makers
    for (const v of p.votes) {
      if (v.direction === p.direction) this.flash(v.agent, dirColor, 2400);
      else if (v.direction) this.flash(v.agent, COLORS.against, 2400, 0.8);
    }
    this.floorFlash(0, dirColor);
    this.orb.position.copy(this._floorCenter(0));
    this._orbColor(dirColor);
    this.orb.visible = true;
    onStage('makers', 'ok');
    await sleep(650);

    const floors = [['reviewers', p.reviews, 1], ['leadership', p.leaders, 2]];
    for (const [key, ops, idx] of floors) {
      await this._moveOrb(this._floorCenter(idx), 650);
      let vetoed = false;
      for (const o of ops) {
        this.flash(o.agent, o.approve ? COLORS.ok : COLORS.veto, 2400, o.approve ? 0.8 : 1);
        if (!o.approve) { vetoed = true; this.floatTag(o.agent, '✋ رفض', '#fca5a5'); }
      }
      if (vetoed) {
        this.floorFlash(idx, COLORS.veto);
        onStage(key, 'no');
        await sleep(350);
        await this._burst(COLORS.veto);
        onStage('end', p);
        await sleep(500);
        return;
      }
      this.floorFlash(idx, COLORS.ok);
      onStage(key, 'ok');
      await sleep(450);
    }
    // floor 4: the CEO
    await this._moveOrb(this._floorCenter(3), 650);
    if (p.approved) {
      this.flash('CEO', COLORS.gold, 3000);
      this.floatTag('CEO', `✍️ ${p.direction > 0 ? 'شراء' : 'بيع'} ${p.symbol}`, '#fde047');
      this.floorFlash(3, COLORS.gold, 2500);
      this.floorFlash(4, COLORS.gold, 2500);
      onStage('ceo', 'gold');
      await this._moveOrb(new THREE.Vector3(0, 3 * H + 4.5, 0), 700);
      await this._burst(COLORS.gold);
    } else {
      this.flash('CEO', COLORS.veto, 2000);
      onStage('ceo', 'no');
      await this._burst(COLORS.veto);
    }
    onStage('end', p);
    await sleep(500);
  }

  _tween(ms, fn, done) { this.tweens.push({ t0: performance.now(), ms, fn, done }); }

  _loop() {
    const tmp = new THREE.Color();
    const tick = (now) => {
      requestAnimationFrame(tick);
      this.tweens = this.tweens.filter((t) => {
        const k = Math.min(1, (now - t.t0) / t.ms);
        t.fn(k);
        if (k >= 1) { t.done && t.done(); return false; }
        return true;
      });
      for (const a of Object.values(this.agents)) {
        let k = 0;
        if (a.pulse) {
          const e = (now - a.pulse.t0) / a.pulse.ms;
          if (e >= 1) a.pulse = null;
          else k = a.pulse.strength * (e < 0.15 ? e / 0.15 : 1 - (e - 0.15) / 0.85);
        }
        tmp.setHex(a.base);
        if (a.pulse) tmp.lerp(a.pulse.color, Math.min(1, k * 1.4));
        a.visorMat.color.copy(tmp);
        a.glow.material.color.copy(tmp);
        a.glow.material.opacity = 0.12 + k * 0.85;
        a.screenMat.emissive.copy(tmp).multiplyScalar(a.isCEO ? 0.9 : 0.25 + k * 0.6);
        a.head.position.y = 1.58 + Math.sin(now / 700 + a.bob) * 0.015; // head bob
      }
      if (this.ring.visible) this.ring.rotation.z = now / 1500;
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
      this.labels.render(this.scene, this.camera);
    };
    requestAnimationFrame(tick);
  }
}
