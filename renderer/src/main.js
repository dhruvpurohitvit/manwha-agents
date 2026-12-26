import {T, V, loadChar, pose, face, settle, drawLayer, drawPlain, box} from './engine.js';
const C = {}; window.C = C;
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

/* ---------- lettering and effects ---------- */
function burst(x, cx, cy, r0, r1, n, seed, col, wmax, a0 = 0, a1 = Math.PI * 2) { const q = rnd(seed); x.fillStyle = col; for (let i = 0; i < n; i++) { const a = a0 + (a1 - a0) * q(), s = r0 * (.75 + q() * .9), w = wmax * (.2 + q()); x.beginPath(); x.moveTo(cx + Math.cos(a) * s, cy + Math.sin(a) * s); x.lineTo(cx + Math.cos(a - w) * r1, cy + Math.sin(a - w) * r1); x.lineTo(cx + Math.cos(a + w) * r1, cy + Math.sin(a + w) * r1); x.fill(); } }
function star(x, cx, cy, r, n, seed, col, k = .42) { const q = rnd(seed); x.fillStyle = col; x.beginPath(); for (let i = 0; i < n * 2; i++) { const a = i / n * Math.PI, s = r * (i % 2 ? k : .72 + q() * .6); x.lineTo(cx + Math.cos(a) * s, cy + Math.sin(a) * s); } x.fill(); }
function sfx(x, txt, cx, cy, s, rot, fill = '#fff', edge = '#120a18', glow = '#ff5a1f') { x.save(); x.translate(cx, cy); x.rotate(rot); x.transform(1, 0, -.22, 1, 0, 0); x.textAlign = 'center'; x.textBaseline = 'middle'; x.lineJoin = 'miter'; x.miterLimit = 3; const L = [...txt]; let X = -L.length * s * .27; L.forEach((c, i) => { const z = s * (1 + .28 * (i / L.length)); x.font = z + 'px Bangers'; const w = x.measureText(c).width; x.save(); x.translate(X + w / 2, (i % 2 ? -1 : 1) * s * .06); x.rotate((i % 2 ? .07 : -.06)); x.strokeStyle = glow; x.lineWidth = z * .3; x.strokeText(c, 0, 0); x.strokeStyle = edge; x.lineWidth = z * .17; x.strokeText(c, 0, 0); x.fillStyle = fill; x.fillText(c, 0, 0); x.restore(); X += w * .98; }); x.restore(); }
function caption(x, lines, cx, cy, s, dark) { x.font = `700 ${s}px ComicNeue`; const w = Math.max(...lines.map(l => x.measureText(l).width)) + s * 1.5, h = lines.length * s * 1.22 + s * .95; x.fillStyle = dark ? '#0d0b18' : '#fffdf6'; x.strokeStyle = dark ? '#fffdf6' : '#0d0b18'; x.lineWidth = s * .09; x.fillRect(cx - w / 2, cy - h / 2, w, h); x.strokeRect(cx - w / 2, cy - h / 2, w, h); x.fillStyle = dark ? '#fff' : '#14111c'; x.textAlign = 'center'; x.textBaseline = 'middle'; lines.forEach((l, i) => x.fillText(l, cx, cy + (i - (lines.length - 1) / 2) * s * 1.22 + s * .06)); }
function speech(x, lines, cx, cy, s, tx, ty, spiky) { x.font = `700 ${s}px ComicNeue`; const w = Math.max(...lines.map(l => x.measureText(l).width)) / 2 + s * (spiky ? 1.7 : 1.25), h = lines.length * s * .62 + s * (spiky ? 1.5 : 1.05), a = Math.atan2(ty - cy, tx - cx); const path = () => { x.beginPath(); const n = spiky ? 44 : 90, q = rnd(4); for (let i = 0; i <= n; i++) { const b = a + .13 + i / n * (Math.PI * 2 - .26), k = spiky ? (i % 2 ? .88 : 1.08 + q() * .17) : 1; x.lineTo(cx + Math.cos(b) * w * k, cy + Math.sin(b) * h * k); } x.lineTo(tx, ty); x.closePath(); }; path(); x.lineJoin = 'round'; x.strokeStyle = '#0d0b18'; x.lineWidth = s * .2; x.stroke(); x.fillStyle = '#fff'; x.fill(); x.fillStyle = '#14111c'; x.textAlign = 'center'; x.textBaseline = 'middle'; lines.forEach((l, i) => x.fillText(l, cx, cy + (i - (lines.length - 1) / 2) * s * 1.2 + s * .06)); }

/* ---------- acting ---------- */
const relaxed = {leftUpperArm: [.3, -1, .02], rightUpperArm: [-.3, -1, .02], leftLowerArm: [.1, -1, .22], rightLowerArm: [-.1, -1, .22], leftUpperLeg: [.12, -1, .02], rightUpperLeg: [-.12, -1, .02], leftLowerLeg: [.04, -1, -.03], rightLowerLeg: [-.04, -1, -.03]};
const stance = {...relaxed, leftUpperLeg: [.26, -1, .1], rightUpperLeg: [-.26, -1, -.06], leftLowerLeg: [.1, -1, -.06], rightLowerLeg: [-.1, -1, -.12], leftUpperArm: [.42, -1, -.14], rightUpperArm: [-.42, -1, -.14], leftLowerArm: [.16, -1, .26], rightLowerArm: [-.16, -1, .26], leftFist: .95, rightFist: .95, spine: [.03, .1, 0], head: [.1, -.12, 0]};
const wind = {y: -.12, hips: [.05, -.5, 0], spine: [.08, -.35, 0], chest: [.05, -.3, 0], neck: [0, .5, 0], head: [.05, .55, 0], leftUpperArm: [.45, -.35, .9], leftLowerArm: [-.3, .6, .75], rightUpperArm: [-.9, -.35, -.75], rightLowerArm: [-.1, .1, 1], leftUpperLeg: [.2, -.8, .65], leftLowerLeg: [.1, -1, -.15], rightUpperLeg: [-.25, -1, -.5], rightLowerLeg: [-.1, -.85, -.6], leftFist: 1, rightFist: 1};
const hit = {y: -.15, hips: [.12, .45, 0], spine: [.14, .3, 0], chest: [.06, .35, 0], neck: [0, -.45, 0], head: [-.12, -.5, .08], rightUpperArm: [.1, .3, 1], rightLowerArm: [.12, .3, 1], leftUpperArm: [.7, -.6, -.65], leftLowerArm: [.15, -.15, 1], leftUpperLeg: [.15, -.62, .8], leftLowerLeg: [.05, -1, -.12], rightUpperLeg: [-.2, -.85, -.65], rightLowerLeg: [-.1, -.7, -.8], leftFist: 1, rightFist: 1};
const reel = {y: -.04, hips: [-.12, .1, 0], spine: [-.2, .1, .05], chest: [-.12, .12, .05], neck: [-.14, .22, .1], head: [-.16, .34, .16], leftUpperArm: [.8, -.25, .55], leftLowerArm: [.6, .1, .75], rightUpperArm: [-.85, -.2, .5], rightLowerArm: [-.6, .25, .7], leftUpperLeg: [.15, -1, .32], leftLowerLeg: [.05, -1, -.1], rightUpperLeg: [-.12, -.95, -.4], rightLowerLeg: [-.05, -.9, -.55], leftFist: .3, rightFist: .35};

const night = {dir: [-.75, .85, .75], shade: '#5a62a8', skin: '#8f7fbd', rim: '#a5ecff', rimDir: [1, .35], amb: '#12183c', grade: '#f2f4ff'};
const S = window.S = {
  roof(t, w, h, first) {
    const j = C.jin, rise = ease(t * 1.6); pose(j, mixPose({...stance, head: [.42, -.1, 0], leftFist: .3, rightFist: .3}, stance, rise)); j.root.position.set(0, .02, 0); j.root.rotation.y = -.42; face(j, {blink: .12, angry: .6}); settle(j, [.75, -.12 + .1 * Math.sin(t * 19), -.25], first ? 60 : 1, first ? 1 / 30 : 1 / 24);
    const z = t * .35, cam = {pos: [-.75, .28, 3.55 - z], at: [.02, 1.13, 0], fov: 38, roll: -.07};
    const env = drawLayer([rooftop()], cam, {...night, dir: [.6, .9, .35], shade: '#6b6cb4', line: 1.5, th: .42, hatch: 0, fogC: '#7a5aa0', fog: .0095, rimDir: [1, 0], focus: [0, 0, 0]}, w, h);
    const L = {...night, rimW: 7, line: 2.1}, ch = drawLayer([j.root], cam, L, w, h);
    return {bg: nightSky(w, h, t), env, ch, plain: () => drawPlain([rooftop(), j.root], cam, w, h), fx(x) { const q = rnd(5); x.strokeStyle = 'rgba(210,235,255,.55)'; x.lineCap = 'round'; for (let i = 0; i < 16; i++) { const y = h * (.3 + q() * .65), l = w * (.05 + q() * .14), X = ((q() + t * 2.2) % 1.2 - .1) * w; x.lineWidth = w * .0022 * (1 + q()); x.beginPath(); x.moveTo(X, y); x.quadraticCurveTo(X + l / 2, y - l * .06, X + l, y + l * .02); x.stroke(); } }};
  },
  close(t, w, h, first) {
    const j = C.jin, k = ease((t - .35) * 3.2); pose(j, {...relaxed, chest: [0, -.1, 0], neck: [lerp(.16, .02, k), 0, 0], head: [lerp(.3, .09, k), lerp(.05, .14, k), lerp(-.06, -.1, k)]}); j.root.position.set(0, 0, 0); j.root.rotation.y = .12; const bl = t < .3 ? 1 : lerp(1, .2, ease((t - .3) * 6)); face(j, {blink: bl, angry: .75 * (1 - bl * .4)}); settle(j, [.55, -.1, -.15], first ? 60 : 1, first ? 1 / 30 : 1 / 24);
    const cam = {pos: [.2, 1.55, .86 - t * .1], at: [.012, 1.605, 0], fov: 25 * Math.max(1, h / w * .82), roll: .1}, L = {...night, dir: [-.9, .55, .7], skin: '#7f70b4', rimW: 12, line: 2.6, th: .4};
    const [bg, x] = canvas(w, h), g = x.createLinearGradient(0, 0, w, h); [[0, '#0b0e2e'], [.5, '#2b2f78'], [1, '#93508f']].forEach(a => g.addColorStop(...a)); x.fillStyle = g; x.fillRect(0, 0, w, h); const q = rnd(17); x.globalCompositeOperation = 'screen'; for (let i = 0; i < 26; i++) { const X = (q() + t * .05) * w * 1.1 - w * .05, Y = h * (.25 + q() * .75), r = w * (.02 + q() * .06), c = ['255,190,110', '130,215,255', '255,130,170'][i % 3]; const gg = x.createRadialGradient(X, Y, r * .6, X, Y, r); gg.addColorStop(0, `rgba(${c},.34)`); gg.addColorStop(.85, `rgba(${c},.5)`); gg.addColorStop(1, `rgba(${c},0)`); x.fillStyle = gg; x.beginPath(); x.arc(X, Y, r, 0, 7); x.fill(); }
    const ch = drawLayer([j.root], cam, {...L, focus: [0, 1.5, 0]}, w, h); return {bg, env: null, ch, plain: () => drawPlain([j.root], cam, w, h), fx() {}};
  },
  punch(t, w, h, first) {
    const j = C.jin, m = C.min, k = ease((t - .16) * 7), after = ease((t - .3) * 1.6); pose(j, mixPose(wind, hit, k)); j.root.rotation.y = Math.PI / 2 - .12; j.root.position.set(0, 0, 0); face(j, {angry: 1, blink: .12, ih: .55 * k}); settle(j, [-1.1 * k, -.05, 0], first ? 40 : 1, first ? 1 / 30 : 1 / 24);
    const up = {...relaxed, leftUpperArm: [.4, -.8, .5], leftLowerArm: [0, .7, .8], rightUpperArm: [-.4, -.8, .5], rightLowerArm: [0, .6, .8], leftFist: 1, rightFist: 1}; const kk = ease((t - .25) * 9); pose(m, mixPose(up, reel, kk)); m.root.rotation.y = -Math.PI / 2 + .35; m.root.scale.setScalar(.93); m.root.position.set(.86 + after * .2, after * .04, .04); face(m, kk > .5 ? {Surprised: .25, blink: .55, aa: .75} : {angry: .8, blink: .1}); settle(m, [1.3 * kk, .25 * kk - .05, 0], first ? 40 : 1, first ? 1 / 30 : 1 / 24);
    const sh = t > .26 && t < .5 ? Math.sin(t * 260) * .018 * (1 - (t - .26) / .24) : 0, cam = {pos: [.55 + sh, 1.0 + sh, 3.0 - k * .3], at: [.6 + sh, 1.22, 0], fov: 38 * Math.max(1, h / w * .82), roll: .13};
    const L = {dir: [.55, .55, .9], shade: '#5b3a78', skin: '#a65f86', rim: '#ffd27a', rimDir: [-1, .15], amb: '#2a0d2e', grade: '#fff3e2', rimW: 9, line: 2.7, th: .42, hatch: .75, focus: [.6, 1.1, 0]};
    const ch = drawLayer([j.root, m.root], cam, L, w, h), hp = V(0, 0, 0); j.vrm.humanoid.getRawBoneNode('rightMiddleProximal').getWorldPosition(hp);
    const c = new T.PerspectiveCamera(cam.fov, w / h, .05, 400); c.position.set(...cam.pos); c.up.set(Math.sin(cam.roll), Math.cos(cam.roll), 0); c.lookAt(...cam.at); c.updateMatrixWorld(true); hp.project(c); const cx = (hp.x + 1) / 2 * w, cy = (1 - hp.y) / 2 * h;
    const [bg, x] = canvas(w, h), D = Math.hypot(w, h), g = x.createRadialGradient(cx, cy, 0, cx, cy, D * .75); [[0, '#fff6cf'], [.12, '#ffc94d'], [.34, '#f2561d'], [.68, '#7a1440'], [1, '#1d0828']].forEach(a => g.addColorStop(...a)); x.fillStyle = g; x.fillRect(0, 0, w, h); burst(x, cx, cy, D * .3, D * 1.1, 80, 3 + (t * 24 | 0), 'rgba(24,6,34,.88)', .017); burst(x, cx, cy, D * .2, D * 1.1, 46, 9 + (t * 24 | 0), 'rgba(255,236,170,.8)', .008); if (k > .7) star(x, cx, cy, w * .27, 15, 8, '#fff8dc', .45);
    return {bg, env: null, ch, cx, cy, plain: () => drawPlain([j.root, m.root], cam, w, h), fx(x) { if (k < .7) return; const q = rnd(21); star(x, cx + w * .012, cy, w * .075 * (1 - after * .6), 11, 14, '#fff', .4); x.fillStyle = '#fff3c9'; x.strokeStyle = '#1b0a20'; x.lineWidth = w * .003; for (let i = 0; i < 26; i++) { const a = -1.9 + q() * 2.9, r = w * (.09 + q() * .3 + after * .1), s = w * (.004 + q() * .012); x.save(); x.translate(cx + Math.cos(a) * r, cy + Math.sin(a) * r); x.rotate(a); x.beginPath(); x.moveTo(s * 2.2, 0); x.lineTo(0, s * .7); x.lineTo(-s, 0); x.lineTo(0, -s * .7); x.closePath(); x.stroke(); x.fill(); x.restore(); } burst(x, cx, cy, D * .55, D * 1.2, 26, 40 + (t * 24 | 0), 'rgba(20,5,28,.9)', .012); }};
  }
};
window.init = async () => { C.jin = await loadChar('HairSample_Male', {Tops_01: 0x3d4660, Hair: 0xdfe4ff, trim: 1}); C.min = await loadChar('Sakurada_Fumiriya', {Hair: 0xf0dcc4, trim: 1}); C.hana = await loadChar('Sendagaya_Shino', {Hair_00_HAIR_02: 0xffffff, Hair: 0x4a5a8c, trim: 0}); C.jin.h = 1; C.min.h = 1.08; C.hana.h = .9; };
const flat = (L, w, h) => { const [c, x] = canvas(w, h); for (const k of [L.bg, L.env, L.ch]) k && x.drawImage(k, 0, 0); L.fx(x); return c; };
window.one = (n, t, w, h) => { document.body.innerHTML = ''; document.body.append(flat(S[n](t, w, h, true), w, h)); };
window.test = () => { document.body.innerHTML = ''; for (const [n, t] of [['roof', .8], ['close', .9], ['punch', .42]]) document.body.append(flat(S[n](t, 620, 820, true), 620, 820)); };

/* ---------- any panel the storyboard asks for ---------- */
const MOOD = {
  night: {L: night, sky: null},
  dusk: {L: {dir: [.8, .6, .7], shade: '#7a4a78', skin: '#b5728f', rim: '#ffd9a0', rimDir: [-1, .3], amb: '#32123a', grade: '#fff0e0'}, sky: ['#2a1c5a', '#8a3f86', '#f0785f', '#ffc27a']},
  day: {L: {dir: [-.6, 1, .8], shade: '#8792c8', skin: '#d79fa8', rim: '#ffffff', rimDir: [1, .4], amb: '#26305a', grade: '#ffffff'}, sky: ['#3f86e0', '#7db8f5', '#bfe2ff', '#f2fbff']},
  menace: {L: {dir: [.2, -.5, .9], shade: '#4a1f48', skin: '#7d3f62', rim: '#ff5a4a', rimDir: [-1, .5], amb: '#260818', grade: '#ffe6e0'}, sky: ['#0c0210', '#3a0a26', '#8a1a30', '#e0442f']}};
const EXPR = {calm: {blink: .16}, angry: {angry: 1, blink: .14}, determined: {angry: .65, blink: .2}, afraid: {Surprised: .3, sad: .7}, sad: {sad: .9, blink: .3}, happy: {happy: .55}, shocked: {Surprised: .75}, smug: {relaxed: .5, angry: .3, blink: .15}};
const POSE = {stand: relaxed, stance, guard: {...stance, leftUpperArm: [.35, -.75, .6], leftLowerArm: [-.1, .75, .7], rightUpperArm: [-.35, -.8, .45], rightLowerArm: [.12, .8, .6], leftFist: 1, rightFist: 1}, point: {...relaxed, chest: [0, -.25, 0], rightUpperArm: [-.15, -.08, 1], rightLowerArm: [-.05, 0, 1], rightFist: .25}, slump: {...relaxed, spine: [.2, 0, 0], chest: [.16, 0, 0], neck: [.2, 0, 0], head: [.25, 0, .05]}, reach: {...relaxed, leftUpperArm: [.3, -.75, .6], leftLowerArm: [-.1, .12, 1], leftFist: .1}};
let street;
function streetSet() { if (street) return street; const G = new T.Group(), q = rnd(41), tx = [windows(5, '#ffc766', '#2b2d6b'), windows(9, '#ffd98f', '#3b3178'), windows(15, '#9fe0ff', '#22265e')]; G.add(box(8, .2, 80, '#5b5f8c', 0, -.1, -34)); for (const s of [-1, 1]) { G.add(box(2.4, .3, 80, '#8a8fba', s * 4.6, -.02, -34)); for (let i = 0; i < 12; i++) { const h = 7 + q() * 13; G.add(box(6, h * 2, 6.4, '#ffffff', s * (8.8 + q()), 0, -4 - i * 6.6, 'glow', tx[(i + (s > 0)) % 3])); if (i % 2) G.add(box(.1, 5, .1, '#30345e', s * 3.7, 2.5, -4 - i * 6), box(1.1, .1, .16, '#fff0c0', s * 3.2, 5, -4 - i * 6, 'glow')); } } for (let i = 0; i < 14; i++) G.add(box(.16, .02, 1.6, '#d8dcf5', 0, .02, -1 - i * 4)); return street = G; }
function gradSky(w, h, cols, seed) { const [c, x] = canvas(w, h), g = x.createLinearGradient(0, 0, 0, h); cols.forEach((k, i) => g.addColorStop(i / (cols.length - 1) * .92, k)); x.fillStyle = g; x.fillRect(0, 0, w, h); const q = rnd(seed + 3); for (let i = 0; i < 5; i++) cloud(x, q() * w, h * (.22 + i * .1), w * (.1 + q() * .1), seed * 7 + i, cols[3], cols[2]); return c; }
function closeBg(w, h, mood, seed) { const [c, x] = canvas(w, h), k = mood === 'night' ? ['#0b0e2e', '#2b2f78', '#93508f', '#ffbe6e'] : MOOD[mood].sky, g = x.createLinearGradient(0, 0, w, h); k.slice(0, 3).forEach((a, i) => g.addColorStop(i / 2, a)); x.fillStyle = g; x.fillRect(0, 0, w, h); const q = rnd(seed + 17); x.globalCompositeOperation = 'screen'; for (let i = 0; i < 26; i++) { const X = q() * w, Y = h * (.2 + q() * .8), r = h * (.03 + q() * .08); x.globalAlpha = .28; x.fillStyle = [k[3], '#82d7ff', '#ff82aa'][i % 3]; x.beginPath(); x.arc(X, Y, r, 0, 7); x.fill(); } return c; }
window.panel = p => {
  const {w, h} = p, cast = (p.cast || []).filter(c => C[c.id]).slice(0, 2), mood = MOOD[p.mood] ? p.mood : 'night', q = rnd((p.seed || 1) + 11); q(); q();
  const out = {layers: {}, meta: {backend: 'toon3d', faces: [], impact: null}}; const png = c => c.toDataURL('image/png');
  const proj = (cam, v) => { const c = new T.PerspectiveCamera(cam.fov, w / h, .05, 400); c.position.set(...cam.pos); c.up.set(Math.sin(cam.roll || 0), Math.cos(cam.roll || 0), 0); c.lookAt(...cam.at); c.updateMatrixWorld(true); v.project(c); return [(v.x + 1) / 2, (1 - v.y) / 2]; };
  const facebox = (cam, c) => { const hd = V(0, 0, 0); c.vrm.humanoid.getRawBoneNode('head').getWorldPosition(hd); const a = proj(cam, V(hd.x, hd.y + .2 * c.root.scale.x, hd.z)), b = proj(cam, V(hd.x, hd.y - .06, hd.z)), r = Math.abs(a[1] - b[1]) * h / w; out.meta.faces.push([a[0] - r * .55, a[1], a[0] + r * .55, b[1]]); };
  if (p.framing === 'clash' && cast.length === 2) {
    const [A, B] = cast.map(c => C[c.id]), keep = [C.jin, C.min]; C.jin = A; C.min = B; const L = S.punch(.45, w, h, true); C.jin = keep[0]; C.min = keep[1]; const [f, x] = canvas(w, h); L.fx(x);
    out.layers = {bg: png(L.bg), ch: png(L.ch), fx: png(f)}; out.meta.impact = [L.cx / w, L.cy / h]; B.root.scale.setScalar(1); return out;
  }
  const close = p.framing === 'close', wide = p.framing === 'wide', side = q() > .5 ? 1 : -1, L0 = MOOD[mood].L; let cam, objs = [], n = cast.length || 0;
  cast.forEach((c, i) => { const k = C[c.id]; k.root.scale.setScalar(1); k.root.position.set(n > 1 ? (i ? .42 : -.42) : 0, 0, n > 1 && close ? (i ? -.25 : .1) : 0); k.root.rotation.y = n > 1 ? (i ? -.75 : .75) : -side * (.15 + q() * .4); pose(k, {...(POSE[c.pose] || (close ? relaxed : stance)), ...(close ? {head: [.06, side * .08, -.04 * side]} : {})}); face(k, EXPR[c.emotion] || EXPR.calm); settle(k, mood === 'day' ? [.15, -.1, 0] : [.55, -.1, -.15], 55); objs.push(k.root); });
  const H = n ? C[cast[0].id].vrm.humanoid.getRawBoneNode('head').getWorldPosition(V(0, 0, 0)).y : 1.55, low = p.angle === 'low', high = p.angle === 'high', off = n > 1 ? 0 : side * (close ? .1 : wide ? .75 : .28) * Math.min(1.2, w / h);
  if (close) cam = {pos: [side * .16 + off, H + (low ? -.14 : high ? .3 : -.01), n > 1 ? 1.5 : .98], at: [off, H + .035, 0], fov: n > 1 ? 34 : 27, roll: side * .07};
  else if (wide) cam = {pos: [side * .5 + off, low ? .3 : high ? 3.1 : 1.25, 4.3], at: [off, low ? 1.25 : .95, 0], fov: 36, roll: side * .05};
  else cam = {pos: [side * .35 + off, low ? .85 : high ? 2.1 : 1.4, n > 1 ? 2.3 : 2.0], at: [off, H - (n > 1 ? .1 : low ? .16 : .24), 0], fov: 36, roll: side * .04};
  if (w < h) cam.fov = Math.min(60, cam.fov * 1.35);
  const L = {...L0, line: close ? 2.6 : 2.2, rimW: close ? 10 : 7, focus: [0, close ? H - .1 : .95, 0], th: .4};
  if (close) out.layers.bg = png(closeBg(w, h, mood, p.seed || 1));
  else { out.layers.bg = png(mood === 'night' ? nightSky(w, h, .3) : gradSky(w, h, MOOD[mood].sky, p.seed || 1)); const day = mood === 'day' || mood === 'dusk'; out.layers.env = png(drawLayer([p.location === 'street' ? streetSet() : rooftop()], cam, {...L0, dir: [.6, .9, .35], line: 1.5, th: .42, hatch: 0, fogC: day ? MOOD[mood].sky[2] : mood === 'menace' ? '#5a1430' : '#7a5aa0', fog: day ? .02 : .0095, focus: [0, 0, 0]}, w, h)); }
  if (n) { out.layers.ch = png(drawLayer(objs, cam, L, w, h)); cast.forEach(c => facebox(cam, C[c.id]));
    const sp = cast.findIndex(c => c.id === p.speaker); if (sp >= 0 && !wide) { const k = C[cast[sp].id], e = EXPR[cast[sp].emotion] || EXPR.calm; face(k, {...e, aa: .6}); k.vrm.update(0); out.layers.ch_open = png(drawLayer(objs, cam, L, w, h)); }
    if (!wide) { cast.forEach(c => { face(C[c.id], {...(EXPR[c.emotion] || {}), blink: 1}); C[c.id].vrm.update(0); }); out.layers.ch_blink = png(drawLayer(objs, cam, L, w, h)); } }
  return out;
};
window.panelTest = l => { document.body.innerHTML = ''; return Promise.all(l.map(async p => { const o = panel(p), [c, x] = canvas(p.w, p.h); document.body.append(c); for (const k of ['bg', 'env', 'ch', 'fx']) if (o.layers[k]) { const i = new Image(); i.src = o.layers[k]; await i.decode(); x.drawImage(i, 0, 0); } x.strokeStyle = 'lime'; o.meta.faces.forEach(f => x.strokeRect(f[0] * p.w, f[1] * p.h, (f[2] - f[0]) * p.w, (f[3] - f[1]) * p.h)); })); };
export {S, C, canvas, flat, caption, speech, sfx, ease, lerp, drawPlain};
