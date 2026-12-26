import {T, V, loadChar, drop, pose, face, settle, drawLayer, box, paint} from './engine.js';
const rnd = s => () => (s = (s * 16807) % 2147483647) / 2147483647;
const ease = x => { x = Math.min(1, Math.max(0, x)); return x * x * (3 - 2 * x); }, lerp = (a, b, k) => a + (b - a) * k;
const mixPose = (A, B, k) => { const o = {}; for (const q of new Set([...Object.keys(A), ...Object.keys(B)])) { const a = A[q], b = B[q]; o[q] = a == null ? b : b == null ? a : Array.isArray(a) ? a.map((v, i) => lerp(v, b[i], k)) : lerp(a, b, k); } return o; };
const canvas = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return [c, c.getContext('2d')]; };

/* ---------- painted skies ---------- */
function cloud(x, cx, cy, s, seed, lit, dark) {
  const q = rnd(seed), P = []; for (let i = 0; i < 26; i++) { const a = q() * 2 - 1; P.push([cx + a * s * 1.7, cy - (1 - a * a) * s * .55 * q(), s * (.16 + .26 * q()) * (1.1 - Math.abs(a) * .7)]); }
  for (const [c, o] of [[lit, 0], [dark, s * .07]]) { x.fillStyle = c; x.beginPath(); for (const [a, b, r] of P) { x.moveTo(a + o + r, b + o); x.arc(a + o * .8, b + o * 1.3, r * (o ? .96 : 1), 0, 7); } x.fill(); }
}
function nightSky(w, h, t) {
  const [c, x] = canvas(w, h), g = x.createLinearGradient(0, 0, 0, h); [[0, '#070a24'], [.38, '#17205a'], [.62, '#46408f'], [.78, '#a4568f'], [.9, '#f0936e']].forEach(a => g.addColorStop(...a)); x.fillStyle = g; x.fillRect(0, 0, w, h);
  const q = rnd(7); for (let i = 0; i < 150; i++) { x.fillStyle = `rgba(230,240,255,${.25 + q() * .7})`; const s = w * (.0008 + q() * q() * .0024); x.beginPath(); x.arc(q() * w, q() * h * .5, s, 0, 7); x.fill(); }
  const mx = w * .66, my = h * .27, r = w * .235, gl = x.createRadialGradient(mx, my, r * .8, mx, my, r * 2.6); gl.addColorStop(0, 'rgba(170,215,255,.62)'); gl.addColorStop(1, 'rgba(120,150,255,0)'); x.fillStyle = gl; x.fillRect(0, 0, w, h);
  x.fillStyle = '#e9f5ff'; x.beginPath(); x.arc(mx, my, r, 0, 7); x.fill(); x.save(); x.clip(); x.fillStyle = 'rgba(150,185,230,.45)'; for (let i = 0; i < 15; i++) { x.beginPath(); x.ellipse(mx + (q() * 2 - 1) * r, my + (q() * 2 - 1) * r, r * (.05 + q() * .22), r * (.04 + q() * .14), q() * 3, 0, 7); x.fill(); } x.restore();
  const d = t * w * .05; cloud(x, w * .1 + d, h * .37, w * .22, 11, '#8a8fdc', '#3a3f8c'); cloud(x, w * .98 + d, h * .43, w * .27, 23, '#b58fd0', '#5a4798'); cloud(x, w * .45 + d * .6, h * .54, w * .3, 5, '#e59bb0', '#84579b'); cloud(x, w * .02 + d * .5, h * .61, w * .3, 31, '#ffb793', '#a45f93');
  return c;
}

/* ---------- places ---------- */
function windows(seed, warm, wall) { const [c, x] = canvas(256, 512), q = rnd(seed); x.fillStyle = wall; x.fillRect(0, 0, 256, 512); for (let r = 0; r < 20; r++) for (let k = 0; k < 8; k++) { const on = q() > .6; x.fillStyle = on ? (q() > .35 ? warm : '#fff3c4') : 'rgba(10,12,45,.55)'; x.fillRect(k * 32 + 7, r * 25.6 + 6, 18, 14); } const t = new T.CanvasTexture(c); t.wrapS = t.wrapT = T.RepeatWrapping; return t; }
let roof;
function rooftop() {
  if (roof) return roof; const G = new T.Group(), q = rnd(99), tx = [windows(3, '#ffc766', '#262a66'), windows(8, '#ffd98f', '#312e74'), windows(13, '#9fe0ff', '#1f2358'), windows(21, '#ffb35c', '#3b3278')];
  for (let i = 0; i < 95; i++) { const z = -26 - q() * 95, x = (q() * 2 - 1) * (10 - z * .7), top = -3 + q() * q() * 17 + (-z * .06), w = 3 + q() * 5; const b = box(w, 32, w, '#ffffff', x, top - 16, z, 'glow', tx[i % 4]); G.add(b); }
  G.add(box(12, .3, 9, '#7d83ad', 0, -.15, -1.5), box(12, .34, .32, '#9da3cc', 0, .17, -2.1), box(12, .06, .44, '#c3c9ea', 0, .37, -2.1));
  for (let i = -6; i <= 6; i++) G.add(box(.05, .95, .05, '#4a4f7c', i, .85, -2.1)); for (const y of [.75, 1.05, 1.32]) G.add(box(12, .035, .035, '#4a4f7c', 0, y, -2.1));
  G.add(box(1.5, 1.05, .9, '#8b90b8', -2.35, .52, -1.2), box(.9, .75, .08, '#4c5180', -2.35, .55, -.74), box(1.3, 2.3, 1.2, '#6d72a0', 3.0, 1.1, -1.2), box(.85, 1.8, .06, '#454a78', 3.0, .92, -.57));
  for (let i = 0; i < 6; i++) G.add(box(.85, .03, .1, '#a9aed3', -2.35, .28 + i * .11, -.7));
  return roof = G;
}

/* ---------- effects ---------- */
function burst(x, cx, cy, r0, r1, n, seed, col, wmax, a0 = 0, a1 = Math.PI * 2) { const q = rnd(seed); x.fillStyle = col; for (let i = 0; i < n; i++) { const a = a0 + (a1 - a0) * q(), s = r0 * (.75 + q() * .9), w = wmax * (.2 + q()); x.beginPath(); x.moveTo(cx + Math.cos(a) * s, cy + Math.sin(a) * s); x.lineTo(cx + Math.cos(a - w) * r1, cy + Math.sin(a - w) * r1); x.lineTo(cx + Math.cos(a + w) * r1, cy + Math.sin(a + w) * r1); x.fill(); } }
function star(x, cx, cy, r, n, seed, col, k = .42) { const q = rnd(seed); x.fillStyle = col; x.beginPath(); for (let i = 0; i < n * 2; i++) { const a = i / n * Math.PI, s = r * (i % 2 ? k : .72 + q() * .6); x.lineTo(cx + Math.cos(a) * s, cy + Math.sin(a) * s); } x.fill(); }

/* ---------- acting ---------- */
const relaxed = {leftUpperArm: [.3, -1, .02], rightUpperArm: [-.3, -1, .02], leftLowerArm: [.1, -1, .22], rightLowerArm: [-.1, -1, .22], leftUpperLeg: [.12, -1, .02], rightUpperLeg: [-.12, -1, .02], leftLowerLeg: [.04, -1, -.03], rightLowerLeg: [-.04, -1, -.03]};
const stance = {...relaxed, leftUpperLeg: [.26, -1, .1], rightUpperLeg: [-.26, -1, -.06], leftLowerLeg: [.1, -1, -.06], rightLowerLeg: [-.1, -1, -.12], leftUpperArm: [.42, -1, -.14], rightUpperArm: [-.42, -1, -.14], leftLowerArm: [.16, -1, .26], rightLowerArm: [-.16, -1, .26], leftFist: .95, rightFist: .95, spine: [.03, .1, 0], head: [.1, -.12, 0]};
const wind = {y: -.12, hips: [.05, -.5, 0], spine: [.08, -.35, 0], chest: [.05, -.3, 0], neck: [0, .5, 0], head: [.05, .55, 0], leftUpperArm: [.45, -.35, .9], leftLowerArm: [-.3, .6, .75], rightUpperArm: [-.9, -.35, -.75], rightLowerArm: [-.1, .1, 1], leftUpperLeg: [.2, -.8, .65], leftLowerLeg: [.1, -1, -.15], rightUpperLeg: [-.25, -1, -.5], rightLowerLeg: [-.1, -.85, -.6], leftFist: 1, rightFist: 1};
const hit = {y: -.15, hips: [.12, .45, 0], spine: [.14, .3, 0], chest: [.06, .35, 0], neck: [0, -.45, 0], head: [-.12, -.5, .08], rightUpperArm: [.1, .3, 1], rightLowerArm: [.12, .3, 1], leftUpperArm: [.7, -.6, -.65], leftLowerArm: [.15, -.15, 1], leftUpperLeg: [.15, -.62, .8], leftLowerLeg: [.05, -1, -.12], rightUpperLeg: [-.2, -.85, -.65], rightLowerLeg: [-.1, -.7, -.8], leftFist: 1, rightFist: 1};
const reel = {y: -.04, hips: [-.12, .1, 0], spine: [-.2, .1, .05], chest: [-.12, .12, .05], neck: [-.14, .22, .1], head: [-.16, .34, .16], leftUpperArm: [.8, -.25, .55], leftLowerArm: [.6, .1, .75], rightUpperArm: [-.85, -.2, .5], rightLowerArm: [-.6, .25, .7], leftUpperLeg: [.15, -1, .32], leftLowerLeg: [.05, -1, -.1], rightUpperLeg: [-.12, -.95, -.4], rightLowerLeg: [-.05, -.9, -.55], leftFist: .3, rightFist: .35};

const night = {dir: [-.75, .85, .75], shade: '#5a62a8', skin: '#8f7fbd', rim: '#a5ecff', rimDir: [1, .35], amb: '#12183c', grade: '#f2f4ff'};
function punch(j, m, w, h, t = .45, first = true) {
    const k = ease((t - .16) * 7), after = ease((t - .3) * 1.6); pose(j, mixPose(wind, hit, k)); j.root.rotation.y = Math.PI / 2 - .12; j.root.position.set(0, 0, 0); face(j, {angry: 1, blink: .12, ih: .55 * k}); settle(j, [-1.1 * k, -.05, 0], first ? 40 : 1, first ? 1 / 30 : 1 / 24);
    const up = {...relaxed, leftUpperArm: [.4, -.8, .5], leftLowerArm: [0, .7, .8], rightUpperArm: [-.4, -.8, .5], rightLowerArm: [0, .6, .8], leftFist: 1, rightFist: 1}; const kk = ease((t - .25) * 9); pose(m, mixPose(up, reel, kk)); m.root.rotation.y = -Math.PI / 2 + .35; m.root.scale.setScalar(.93); m.root.position.set(.86 + after * .2, after * .04, .04); face(m, kk > .5 ? {Surprised: .25, blink: .55, aa: .75} : {angry: .8, blink: .1}); settle(m, [1.3 * kk, .25 * kk - .05, 0], first ? 40 : 1, first ? 1 / 30 : 1 / 24);
    const sh = t > .26 && t < .5 ? Math.sin(t * 260) * .018 * (1 - (t - .26) / .24) : 0, cam = {pos: [.5 + sh, .95 + sh, 2.75 - k * .3], at: [.56 + sh, 1.5, 0], fov: 40 * Math.max(1, h / w * .82), roll: .13};
    const L = {dir: [.55, .55, .9], shade: '#5b3a78', skin: '#a65f86', rim: '#ffd27a', rimDir: [-1, .15], amb: '#2a0d2e', grade: '#fff3e2', rimW: 9, line: 2.7, th: .42, hatch: .75, focus: [.6, 1.1, 0]};
    const ch = drawLayer([j.root, m.root], cam, L, w, h), hp = V(0, 0, 0); j.vrm.humanoid.getRawBoneNode('rightMiddleProximal').getWorldPosition(hp);
    const c = new T.PerspectiveCamera(cam.fov, w / h, .05, 400); c.position.set(...cam.pos); c.up.set(Math.sin(cam.roll), Math.cos(cam.roll), 0); c.lookAt(...cam.at); c.updateMatrixWorld(true); hp.project(c); const cx = (hp.x + 1) / 2 * w, cy = (1 - hp.y) / 2 * h;
    const [bg, x] = canvas(w, h), D = Math.hypot(w, h), g = x.createRadialGradient(cx, cy, 0, cx, cy, D * .75); [[0, '#fff6cf'], [.12, '#ffc94d'], [.34, '#f2561d'], [.68, '#7a1440'], [1, '#1d0828']].forEach(a => g.addColorStop(...a)); x.fillStyle = g; x.fillRect(0, 0, w, h); burst(x, cx, cy, D * .3, D * 1.1, 80, 3 + (t * 24 | 0), 'rgba(24,6,34,.88)', .017); burst(x, cx, cy, D * .2, D * 1.1, 46, 9 + (t * 24 | 0), 'rgba(255,236,170,.8)', .008); if (k > .7) star(x, cx, cy, w * .27, 15, 8, '#fff8dc', .45);
    return {bg, env: null, ch, cx, cy, fx(x) { if (k < .7) return; const q = rnd(21); star(x, cx + w * .012, cy, w * .075 * (1 - after * .6), 11, 14, '#fff', .4); x.fillStyle = '#fff3c9'; x.strokeStyle = '#1b0a20'; x.lineWidth = w * .003; for (let i = 0; i < 26; i++) { const a = -1.9 + q() * 2.9, r = w * (.09 + q() * .3 + after * .1), s = w * (.004 + q() * .012); x.save(); x.translate(cx + Math.cos(a) * r, cy + Math.sin(a) * r); x.rotate(a); x.beginPath(); x.moveTo(s * 2.2, 0); x.lineTo(0, s * .7); x.lineTo(-s, 0); x.lineTo(0, -s * .7); x.closePath(); x.stroke(); x.fill(); x.restore(); } burst(x, cx, cy, D * .55, D * 1.2, 26, 40 + (t * 24 | 0), 'rgba(20,5,28,.9)', .012); }};
}
/* ---------- cast ---------- */
const MODELS = {HairSample_Male: {male: 1, trim: 1}, Sakurada_Fumiriya: {male: 1, trim: 1, shirt: 1}, Sendagaya_Shino: {clip: /HAIR_02/, shirt: 1}, Sendagaya_Shibu: {clip: /HAIR_02/, shirt: 1}, Darkness_Shibu: {age: 'adult'}};
const CAST = {jin: {model: 'HairSample_Male', tint: {hair: '#1b1e2c', top: '#333a50'}}, min: {model: 'Sakurada_Fumiriya', tint: {hair: '#d9bd92'}}, hana: {model: 'Sendagaya_Shino', tint: {hair: '#1f2a4d'}}};
const pool = new Map();
async function actor(c) {
  const d = CAST[c.id] || {}, model = c.model || d.model || 'HairSample_Male', tint = c.model || c.tint ? c.tint || {} : d.tint; if (!MODELS[model]) throw Error('unknown character model ' + model);
  const k = c.id + model + JSON.stringify(tint); let v = pool.get(k); if (!v) v = await loadChar(model, tint, MODELS[model]); pool.delete(k); pool.set(k, v);
  if (pool.size > 4) { const [o, x] = pool.entries().next().value; pool.delete(o); drop(x); } return v; // keep memory flat over long series
}
window.init = () => {};

/* ---------- any panel the storyboard asks for ---------- */
const MOOD = {
  night: {L: night, sky: null},
  dusk: {L: {dir: [.8, .6, .7], shade: '#7a4a78', skin: '#b5728f', rim: '#ffd9a0', rimDir: [-1, .3], amb: '#32123a', grade: '#fff0e0'}, sky: ['#2a1c5a', '#8a3f86', '#f0785f', '#ffc27a']},
  day: {L: {dir: [-.6, 1, .8], shade: '#8792c8', skin: '#d79fa8', rim: '#ffffff', rimDir: [1, .4], amb: '#26305a', grade: '#ffffff'}, sky: ['#3f86e0', '#7db8f5', '#bfe2ff', '#f2fbff']},
  menace: {L: {dir: [.75, .3, -.5], glow: 1, eyeC: '#ff3a24', shade: '#34122e', skin: '#2b0d1c', rim: '#ff5a4a', rimDir: [-1, .5], amb: '#260818', grade: '#ffe6e0'}, sky: ['#0c0210', '#3a0a26', '#8a1a30', '#e0442f']}};
const EXPR = {calm: {blink: .16}, angry: {angry: 1, blink: .1}, determined: {angry: .65, blink: .16}, afraid: {Surprised: .3, sad: .7}, sad: {sad: .9, blink: .3}, happy: {happy: .55}, shocked: {Surprised: .75}, smug: {relaxed: .5, angry: .3, blink: .15}};
const POSE = {
  stand: relaxed, stance,
  guard: {...stance, leftUpperArm: [.35, -.75, .6], leftLowerArm: [-.1, .75, .7], rightUpperArm: [-.35, -.8, .45], rightLowerArm: [.12, .8, .6], leftFist: 1, rightFist: 1},
  point: {...relaxed, chest: [0, -.25, 0], rightUpperArm: [-.2, -.02, 1], rightLowerArm: [-.04, .04, 1], rightHand: [.12, 0, 0], rightFist: [0, .95, 1, 1]},
  slump: {...relaxed, spine: [.2, 0, 0], chest: [.16, 0, 0], neck: [.2, 0, 0], head: [.25, 0, .05]},
  reach: {...relaxed, leftUpperArm: [.3, -.75, .6], leftLowerArm: [-.1, .12, 1], leftFist: .1},
  punch: {...hit, hips: [.08, .35, 0], y: -.06, head: [-.05, -.3, 0], neck: [0, -.3, 0], rightUpperArm: [.14, -.16, 1], rightLowerArm: [.12, -.02, 1], leftUpperArm: [.55, -.8, -.1], leftLowerArm: [-.2, .6, .8]},
  arms_crossed: {...relaxed, chest: [-.05, 0, 0], leftUpperArm: [.38, -1, .32], rightUpperArm: [-.38, -1, .42], leftLowerArm: [-1, .18, .42], rightLowerArm: [1, .22, .55], leftFist: .5, rightFist: .5},
  sit: {...relaxed, y: -.44, spine: [.08, 0, 0], leftUpperLeg: [.18, -.08, 1], rightUpperLeg: [-.18, -.08, 1], leftLowerLeg: [.04, -1, .06], rightLowerLeg: [-.04, -1, .06], leftUpperArm: [.22, -1, .3], rightUpperArm: [-.22, -1, .3], leftLowerArm: [-.05, -.35, 1], rightLowerArm: [.05, -.35, 1], seat: 1},
  walk: {...relaxed, y: -.02, leftUpperLeg: [.08, -1, .42], leftLowerLeg: [.02, -1, .1], rightUpperLeg: [-.08, -1, -.3], rightLowerLeg: [-.02, -1, -.62], leftUpperArm: [.28, -1, -.38], rightUpperArm: [-.28, -1, .36], leftLowerArm: [.05, -1, .12], rightLowerArm: [-.05, -.9, .6]},
  run: {...relaxed, y: -.05, spine: [.2, .12, 0], head: [-.12, 0, 0], leftUpperLeg: [.06, -.55, .9], leftLowerLeg: [.02, -1, -.25], rightUpperLeg: [-.08, -1, -.6], rightLowerLeg: [-.02, -.35, -1], leftUpperArm: [.4, -.8, -.75], leftLowerArm: [-.1, -.5, 1], rightUpperArm: [-.35, -.85, .55], rightLowerArm: [.2, .55, .9], leftFist: .8, rightFist: .8}};

/* ---------- places: plain boxes, coloured once per mood ---------- */
const sets = {}, AIR = {night: ['#2a3580', '#46407f'], dusk: ['#ffb27a', '#c86a72'], day: ['#c9ecff', '#cfe2ff'], menace: ['#b3203a', '#5a1430']};
const memo = (k, f) => sets[k] ||= f(new T.Group());
function street(mood) { return memo('street', G => { const q = rnd(41), tx = [windows(5, '#ffc766', '#2b2d6b'), windows(9, '#ffd98f', '#3b3178'), windows(15, '#9fe0ff', '#22265e')]; G.add(box(8, .2, 80, '#5b5f8c', 0, -.1, -34)); for (const s of [-1, 1]) { G.add(box(2.4, .3, 80, '#8a8fba', s * 4.6, -.02, -34)); for (let i = 0; i < 12; i++) { const h = 7 + q() * 13; G.add(box(6, h * 2, 6.4, '#ffffff', s * (8.8 + q()), 0, -4 - i * 6.6, 'glow', tx[(i + (s > 0)) % 3])); if (i % 2) G.add(box(.1, 5, .1, '#30345e', s * 3.7, 2.5, -4 - i * 6), box(1.1, .1, .16, '#fff0c0', s * 3.2, 5, -4 - i * 6, 'glow')); } } for (let i = 0; i < 14; i++) G.add(box(.16, .02, 1.6, '#d8dcf5', 0, .02, -1 - i * 4)); return G; }); }
const pane = (G, x, y, z, w, h, side, mood) => { const [a, b] = AIR[mood], f = side ? (w, h, c, y, z2, k, t = .06) => box(t, h, w, c, x, y, z2, k) : (w, h, c, y, x2, k, t = .06) => box(w, h, t, c, x2, y, z, k), o = side ? z : x; G.add(f(w, h, a, y, o, 'glow'), f(w, h * .3, b, y - h * .35, o, 'glow', .07)); for (const d of [-.5, 0, .5]) G.add(f(.06, h + .1, '#e6e9f8', y, o + d * w, 'env', .12)); for (const d of [-.5, .1, .5]) G.add(f(w + .06, .06, '#e6e9f8', y + d * h, o, 'env', .12)); };
const room = (G, w, z0, h, wall, floor, low) => { const l = 5.5 - z0, c = (5.5 + z0) / 2; G.add(box(w, .2, l, floor, 0, -.1, c), box(w, .2, l, '#c9cde6', 0, h + .1, c), box(w, h, .2, wall, 0, h / 2, z0 - .1)); for (const s of [-1, 1]) G.add(box(.2, h, l, wall, s * (w / 2 + .1), h / 2, c), box(.06, .95, l, low, s * (w / 2 - .02), .47, c)); G.add(box(w, .95, .06, low, 0, .47, z0 + .03)); return G; };
const desk = (G, x, z, r = 0) => { const g = new T.Group(); g.add(box(.72, .05, .5, '#d9a566', 0, .74, 0), box(.66, .14, .44, '#8d6a4a', 0, .64, 0), box(.42, .05, .42, '#d9a566', 0, .44, .52), box(.42, .34, .04, '#d9a566', 0, .74, .74)); for (const a of [-.32, .32]) for (const b of [-.2, .2]) g.add(box(.035, .72, .035, '#5b628f', a, .36, b)); for (const a of [-.18, .18]) g.add(box(.035, .9, .035, '#5b628f', a, .45, .72), box(.035, .44, .035, '#5b628f', a, .22, .34)); g.position.set(x, 0, z); g.rotation.y = r; G.add(g); };
const PLACES = {
  rooftop, street,
  classroom: m => memo('classroom' + m, G => { room(G, 8.4, -5, 3.3, '#d8d3dc', '#b98f66', '#8f7a78'); G.add(box(4.6, 1.3, .06, '#24483f', -.4, 1.75, -4.95), box(4.8, .07, .1, '#a9794c', -.4, 1.06, -4.9), box(4.8, .07, .1, '#a9794c', -.4, 2.44, -4.9), box(1.2, .9, .6, '#a9794c', -2.4, .5, -4.1), box(.5, .5, .04, '#f7f7ff', 3.3, 2.5, -4.95)); for (let i = 0; i < 4; i++) pane(G, -4.15, 1.95, -3.7 + i * 2.1, 1.7, 1.7, 1, m); for (const x of [-2.5, -1.1, 1.3, 2.7]) for (const z of [-3, -1.7]) desk(G, x, z); for (const x of [-2.6, 2.6]) desk(G, x, -.2); for (const z of [-3, 0]) G.add(box(1.6, .06, .16, '#fffbe6', 0, 3.22, z, 'glow')); return G; }),
  corridor: m => memo('corridor' + m, G => { room(G, 3.8, -26, 3, '#dcd8e2', '#9aa2c4', '#7f88b3'); for (let i = 0; i < 9; i++) { const z = 1 - i * 3; pane(G, -1.85, 1.75, z, 1.9, 1.45, 1, m); G.add(box(.08, 2.1, 1, '#b57a4e', 1.86, 1.05, z - .2), box(.1, .5, .3, m === 'day' ? '#d7ecff' : '#ffe2a0', 1.85, 1.6, z - .2, 'glow'), box(.14, .8, .6, '#6b75a8', 1.82, 1.2, z - 1.6), box(1.1, .05, .14, '#fffbe6', 0, 2.95, z, 'glow')); } pane(G, 0, 1.6, -25.8, 2.2, 1.8, 0, m); return G; }),
  alley: m => memo('alley' + m, G => { const q = rnd(23); G.add(box(4, .2, 40, '#5a5672', 0, -.1, -14)); for (const s of [-1, 1]) for (let i = 0; i < 7; i++) { const z = 3 - i * 4.2, x = s * (2.9 + q() * .3); G.add(box(2, 9 + q() * 6, 4.15, ['#8a5a5e', '#6d6286', '#7a6a78'][i % 3], x, 4, z)); for (let k = 0; k < 14; k++) G.add(box(.02, .03, 4.1, '#5a4152', x - s * 1.005, .25 + k * .34, z)); G.add(box(.06, .9, .7, q() > .5 ? '#ffd27a' : '#2c2f5c', x - s * 1.02, 2.9, z + 1, 'glow'), box(.5, .5, .75, '#aab0cc', x - s * 1.2, 2.1, z - .9), box(.09, 8, .09, '#3c3f66', x - s * 1.08, 4, z - 1.7)); } G.add(box(.8, 1, .8, '#3f6a5c', -1.45, .5, -1.6), box(.86, .08, .86, '#2c4c44', -1.45, 1.04, -1.6), box(.5, .4, .5, '#a07a50', 1.5, .2, -1.2), box(.45, .35, .45, '#b98d5e', 1.45, .58, -1.25), box(.1, .5, 1.1, '#ff5a86', -1.75, 2.9, -4.5, 'glow'), box(.1, .5, .9, '#5fe0e8', 1.75, 3.3, -7.5, 'glow')); return G; }),
  forest: m => memo('forest' + m, G => { const q = rnd(77), c = m === 'day' ? ['#5fa04e', '#7fbb58', '#3f7f4c'] : m === 'dusk' ? ['#b5623e', '#8f4a4a', '#d98a48'] : ['#2f5a58', '#3a6b5e', '#25474f']; G.add(box(80, .2, 80, m === 'day' ? '#7fae5c' : '#4a6a5c', 0, -.1, -34), box(1.7, .03, 80, '#a8926f', .2, .01, -34)); for (let i = 0; i < 46; i++) { const s = i % 2 ? 1 : -1, z = -1.6 - i * .75, x = s * (2 + q() * (3 + i * .16)), h = 4 + q() * 3, t = new T.Group(); t.add(box(.26 + q() * .16, h, .3, '#5d4438', 0, h / 2, 0)); for (let k = 0; k < 4; k++) { const e = new T.Mesh(new T.IcosahedronGeometry(1 + q() * .8, 1)); paint(e, c[(i + k) % 3]); e.position.set((q() - .5) * 2, h + (q() - .5) * 1.6, (q() - .5) * 1.6); t.add(e); } t.position.set(x, 0, z); G.add(t); } for (let i = 0; i < 26; i++) { const e = new T.Mesh(new T.IcosahedronGeometry(.25 + q() * .3, 0)); paint(e, c[i % 3]); e.position.set((i % 2 ? 1 : -1) * (1.5 + q() * 3), .1, -1 - q() * 14); G.add(e); } return G; }),
  bedroom: m => memo('bedroom' + m, G => { room(G, 5.4, -3, 2.8, '#c5bfd6', '#a87f5e', '#a59dc0'); pane(G, -.5, 1.65, -2.95, 1.7, 1.35, 0, m); G.add(box(.34, 1.7, .1, '#5b6cae', -1.6, 1.65, -2.85), box(.34, 1.7, .1, '#5b6cae', .6, 1.65, -2.85), box(1.3, .32, 2.1, '#8d6a4a', -1.95, .18, -1.75), box(1.24, .2, 2.04, '#eef0fb', -1.95, .43, -1.75), box(1.28, .14, 1.3, '#4a5a9c', -1.95, .54, -1.35), box(.7, .14, .36, '#ffffff', -1.95, .58, -2.5), box(1.3, .06, .6, '#c99a68', 1.8, .75, -2.55), box(.06, .74, .56, '#8d6a4a', 1.2, .37, -2.55), box(.06, .74, .56, '#8d6a4a', 2.4, .37, -2.55), box(.62, .38, .04, '#8fe0ff', 1.75, 1.05, -2.75, 'glow'), box(1.1, .05, .24, '#c99a68', 1.8, 1.75, -2.85), box(1.5, .02, 1.3, '#7c5a86', .5, .01, -.9)); ['#ff5a4a', '#ffc94d', '#5fa0e8', '#e8e8f5', '#7a4a9c', '#4ab58a'].forEach((c, i) => G.add(box(.07, .2 + i % 3 * .04, .16, c, 1.4 + i * .1, 1.88, -2.85))); return G; })};
function gradSky(w, h, cols, seed) { const [c, x] = canvas(w, h), g = x.createLinearGradient(0, 0, 0, h); cols.forEach((k, i) => g.addColorStop(i / (cols.length - 1) * .92, k)); x.fillStyle = g; x.fillRect(0, 0, w, h); const q = rnd(seed + 3); for (let i = 0; i < 5; i++) cloud(x, q() * w, h * (.22 + i * .1), w * (.1 + q() * .1), seed * 7 + i, cols[3], cols[2]); return c; }
// Close-up backdrops: 'bokeh', 'slash' (flat colour cut by diagonals), 'white' (ink speed lines on paper), 'focus' (lines towards the face), 'red' (black strokes on red).
function closeBg(w, h, mood, seed, kind, fx) {
  const [c, x] = canvas(w, h), k = mood === 'night' ? ['#0b0e2e', '#2b2f78', '#93508f', '#ffbe6e'] : MOOD[mood].sky, q = rnd(seed + 17), D = Math.hypot(w, h), fy = h * .42, fill = a => { x.fillStyle = a; x.fillRect(0, 0, w, h); };
  if (kind === 'white') { fill('#fbf9f4'); for (let i = 0; i < 60; i++) { const y = q() * h * 1.3 - h * .15, l = w * (.15 + q() * .6), r = q() > .5; x.fillStyle = q() > .8 ? k[1] : '#14101c'; x.beginPath(); const X = r ? w : 0, s = r ? -1 : 1, t = h * (.001 + q() * q() * .011); x.moveTo(X, y - t); x.lineTo(X + s * l, y - s * l * .22); x.lineTo(X, y + t); x.fill(); } return c; }
  if (kind === 'red') { const g = x.createRadialGradient(fx, fy, 0, fx, fy, D * .8); [[0, '#ff4a2c'], [.45, '#c3121f'], [1, '#2a0410']].forEach(a => g.addColorStop(...a)); fill(g); burst(x, fx, fy, D * .22, D * 1.1, 60, seed + 5, '#12020a', .02); return c; }
  if (kind === 'focus') { fill(k[2]); burst(x, fx, fy, D * .1, D * 1.1, 34, seed + 9, k[3], .035); burst(x, fx, fy, D * .28, D * 1.1, 90, seed + 5, k[0], .013); return c; }
  if (kind === 'slash') { fill(k[1]); const A = q() * w * .4; for (const [a, b, col] of [[.0, .5, k[2]], [.42, .5, k[3]], [.56, .62, '#ffffff'], [.8, 1.3, k[0]]]) { x.fillStyle = col; x.beginPath(); x.moveTo(a * w + A, 0); x.lineTo(b * w + A, 0); x.lineTo(b * w - h * .7 + A, h); x.lineTo(a * w - h * .7 + A, h); x.fill(); } return c; }
  const g = x.createLinearGradient(0, 0, w, h); k.slice(0, 3).forEach((a, i) => g.addColorStop(i / 2, a)); fill(g); x.globalCompositeOperation = 'screen'; for (let i = 0; i < 26; i++) { const X = q() * w, Y = h * (.2 + q() * .8), r = h * (.03 + q() * .08); x.globalAlpha = .28; x.fillStyle = [k[3], '#82d7ff', '#ff82aa'][i % 3]; x.beginPath(); x.arc(X, Y, r, 0, 7); x.fill(); } return c;
}

/* One panel as JSON:
   {w, h, framing: close|medium|wide|clash, angle: eye|low|high, mood: night|dusk|day|menace, seed, speaker, backdrop?: bokeh|slash|white|focus|red,
    location: rooftop|street|classroom|corridor|alley|forest|bedroom,
    cast: [{id, pose, emotion, model?, tint?}]}   up to two people; clash needs two, the first one hits the second.
   model is a name in MODELS. tint repaints it: {hair, top, bottom, shoes, neck, eyes, skin: '#rrggbb', height: .85-1.12, age: child|teen|adult}. Without model, id picks from CAST.
   Answer: {layers: {bg, env?, ch, ch_open?, ch_blink?, fx?} as PNG data, meta: {backend, faces: [[x0, y0, x1, y1]], impact: [x, y] | null}}, all positions 0 to 1. */
window.panel = async p => {
  const {w, h} = p, cast = (p.cast || []).slice(0, 2), who = []; for (const c of cast) who.push(await actor(c));
  const mood = MOOD[p.mood] ? p.mood : 'night', q = rnd((p.seed || 1) + 11), n = cast.length, png = c => c.toDataURL('image/png'); q(); q();
  const out = {layers: {}, meta: {backend: 'toon3d', faces: [], impact: null}};
  const headAt = c => c.vrm.humanoid.getRawBoneNode('head').getWorldPosition(V(0, 0, 0));
  const facebox = (cam, c) => { const c3 = new T.PerspectiveCamera(cam.fov, w / h, .05, 400); c3.position.set(...cam.pos); c3.up.set(Math.sin(cam.roll || 0), Math.cos(cam.roll || 0), 0); c3.lookAt(...cam.at); c3.updateMatrixWorld(true); const at = d => { const v = headAt(c); v.y += d; v.project(c3); return [(v.x + 1) / 2, (1 - v.y) / 2]; }, a = at(.175), b = at(-.06), r = Math.abs(a[1] - b[1]) * h / w; out.meta.faces.push([a[0] - r * .5, a[1], a[0] + r * .5, b[1]]); };
  if (p.framing === 'clash' && n === 2) {
    const L = punch(...who, w, h), [f, x] = canvas(w, h); L.fx(x);
    out.layers = {bg: png(L.bg), ch: png(L.ch), fx: png(f)}; out.meta.impact = [L.cx / w, L.cy / h]; who[1].root.scale.setScalar(1); return out;
  }
  const close = p.framing === 'close', wide = p.framing === 'wide', low = p.angle === 'low', high = p.angle === 'high', side = q() > .5 ? 1 : -1, objs = [], jab = n === 1 && !wide && cast[0].pose === 'punch';
  cast.forEach((c, i) => { const k = who[i], P = POSE[c.pose] || (close ? relaxed : stance); k.root.scale.setScalar(1); k.root.position.set(n > 1 ? (i ? .4 : -.4) : 0, 0, n > 1 && close ? (i ? -.25 : .1) : 0); k.root.rotation.y = n > 1 ? (i ? -.75 : .75) : jab ? 0 : -side * (.15 + q() * .4);
    pose(k, {...P, ...(close && !jab ? {head: [low ? .16 : .06, side * .08, -.05 * side]} : {})}); face(k, EXPR[c.emotion] || EXPR.calm); settle(k, mood === 'day' ? [.15, -.1, 0] : [.55, -.1, -.15], 55); objs.push(k.root);
    if (P.seat && !close) { const b = box(.46, .1, .46, '#8d6a4a', k.root.position.x, k.bone('hips').getWorldPosition(V(0, 0, 0)).y - .15, -.05); const l = box(.36, b.position.y, .36, '#5b628f', b.position.x, b.position.y / 2 - .05, -.05); objs.push(b, l); } });
  const hd = n ? headAt(who[0]) : V(0, 1.5, 0), H = n > 1 ? (hd.y + headAt(who[1]).y) / 2 : hd.y, off = n > 1 ? 0 : side * (close ? .1 : wide ? .75 : .26) * Math.min(1.2, w / h), X = n > 1 ? 0 : hd.x;
  let cam;
  if (jab) cam = {pos: [side * .16 + hd.x, H - .22, hd.z + 1.02], at: [hd.x + off * .3, H - .06, 0], fov: 66, roll: side * .12};
  else if (close) cam = {pos: [X + side * .16 + off, H + (low ? -.3 : high ? .3 : -.01), hd.z + (n > 1 ? 1.45 : .86)], at: [X + off, H + .03, hd.z], fov: n > 1 ? 34 : 27, roll: side * .07};
  else if (wide) cam = {pos: [side * .5 + off, low ? .14 : high ? 2.7 : 1.2, low ? 3.1 : 4.2], at: [off, low ? 1.12 : .92, 0], fov: low ? 46 : 36, roll: side * (low ? .09 : .05)};
  else cam = {pos: [side * .35 + off, low ? .55 : high ? 2.05 : H - .1, n > 1 ? 2.25 : low ? 1.55 : 1.9], at: [off, H - (n > 1 ? .12 : low ? .2 : .24), 0], fov: low ? 44 : 36, roll: side * (low ? .08 : .04)};
  if (w < h) cam.fov = Math.min(62, cam.fov * 1.35);
  const L0 = MOOD[mood].L, L = {...L0, line: close ? 2.6 : 2.2, rimW: close ? 11 : 8, focus: [0, close ? H - .1 : .95, 0], th: .4};
  // Close-ups are lit from one side, so a hard shadow cuts across the face. Menace turns the face black and leaves the eyes.
  if (close && mood !== 'menace') { L.dir = [-side * .95, .62, .5]; L.rimDir = [side, .25]; }
  if (close) { const kinds = mood === 'menace' ? ['red'] : cast.some(c => /angry|shocked/.test(c.emotion)) ? ['focus', 'white', 'slash'] : ['slash', 'bokeh', 'white', 'bokeh']; out.layers.bg = png(closeBg(w, h, mood, p.seed || 1, p.backdrop || kinds[(p.seed || 1) % kinds.length], w / 2 - side * w * .1)); }
  else { const day = mood === 'day' || mood === 'dusk', inside = /class|corr|bed/.test(p.location), place = PLACES[p.location] || rooftop; out.layers.bg = png(mood === 'night' ? nightSky(w, h, .3) : gradSky(w, h, MOOD[mood].sky, p.seed || 1));
    out.layers.env = png(drawLayer([place(mood)], cam, {...L0, glow: 0, dir: [.6, .9, .35], shade: mood === 'menace' ? '#8a4268' : inside && !day ? '#4c4a86' : L0.shade, line: 1.5, th: .42, hatch: 0, fogC: day ? MOOD[mood].sky[2] : mood === 'menace' ? '#5a1430' : p.location === 'forest' ? '#33427e' : '#7a5aa0', fog: inside ? .004 : p.location === 'forest' ? .03 : day ? .02 : .0095, focus: [0, 0, 0]}, w, h)); }
  if (n) { const draw = () => png(drawLayer(objs, cam, L, w, h)); out.layers.ch = draw(); who.forEach(c => facebox(cam, c));
    const sp = cast.findIndex(c => c.id === p.speaker); if (sp >= 0 && !wide) { face(who[sp], {...(EXPR[cast[sp].emotion] || EXPR.calm), aa: .6}); who[sp].vrm.update(0); out.layers.ch_open = draw(); }
    if (!wide) { cast.forEach((c, i) => { face(who[i], {...(EXPR[c.emotion] || {}), blink: 1}); who[i].vrm.update(0); }); out.layers.ch_blink = draw(); } }
  return out;
};
window.panelTest = async l => { document.body.innerHTML = ''; for (const p of l) { const o = await panel(p), [c, x] = canvas(p.w, p.h); document.body.append(c); for (const k of ['bg', 'env', 'ch', 'fx']) if (o.layers[k]) { const i = new Image(); i.src = o.layers[k]; await i.decode(); x.drawImage(i, 0, 0); } if (p.boxes) { x.strokeStyle = 'lime'; o.meta.faces.forEach(f => x.strokeRect(f[0] * p.w, f[1] * p.h, (f[2] - f[0]) * p.w, (f[3] - f[1]) * p.h)); } } };
