// Turns posed 3D characters into inked, two-tone manhwa layers.
import * as T from 'three';
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js';
import {VRMLoaderPlugin, VRMUtils} from '@pixiv/three-vrm';
T.ColorManagement.enabled = false;
export {T};
export const V = (x, y, z) => new T.Vector3(x, y, z);
const NEAR = .05, FAR = 400;
let R;
export const renderer = () => { if (!R) { R = new T.WebGLRenderer({alpha: true, antialias: false, preserveDrawingBuffer: true, premultipliedAlpha: false}); R.outputColorSpace = T.LinearSRGBColorSpace; R.shadowMap.enabled = true; R.shadowMap.type = T.PCFShadowMap; } return R; };

const CAT = {skin: 1, face: 2, hair: 3, cloth: 4, eye: 5, env: 6, glow: 7};
const idMat = c => new T.MeshBasicMaterial({color: new T.Color(c / 8, 0, 0), side: T.DoubleSide});
const nMat = new T.MeshNormalMaterial({side: T.DoubleSide});
const sMat = new T.MeshLambertMaterial({color: 0xffffff, side: T.DoubleSide});
const ids = Object.fromEntries(Object.entries(CAT).map(([k, v]) => [k, idMat(v)]));

// Normals and depth skip the see-through parts of a texture, otherwise lace hems get a floating outline.
const cutMat = map => { const m = new T.MeshNormalMaterial({side: T.DoubleSide}); m.onBeforeCompile = s => { s.uniforms.cut = {value: map}; s.vertexShader = 'varying vec2 vC;\n' + s.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvC=uv;'); s.fragmentShader = 'varying vec2 vC;uniform sampler2D cut;\n' + s.fragmentShader.replace('void main() {', 'void main() {\nif(texture2D(cut,vC).a<.5)discard;'); }; m.customProgramCacheKey = () => 'cut'; return m; };
// Repaint a texture in a new colour and keep its folds and strands. Cloth keeps its white parts (shirts, trims).
function repaint(map, color, keep) {
  const t = small(map), c = t.image, x = c.getContext('2d');
  const d = x.getImageData(0, 0, c.width, c.height), a = d.data, k = new T.Color(color); let s = 0, n = 0; const lum = i => (a[i] * .3 + a[i + 1] * .59 + a[i + 2] * .11) / 255;
  for (let i = 0; i < a.length; i += 16) if (a[i + 3] > 128) { const l = lum(i); if (l > .015 && (!keep || l < .7)) { s += l; n++; } } const avg = Math.max(.03, s / (n || 1));
  for (let i = 0; i < a.length; i += 4) { const l = lum(i), g = Math.min(1.7, .35 + .65 * l / avg), m = keep ? Math.min(1, Math.max(0, (.8 - l) / .2)) : 1; [k.r, k.g, k.b].forEach((v, j) => a[i + j] = a[i + j] * (1 - m) + Math.min(1, v * g) * 255 * m); }
  x.putImageData(d, 0, 0); return t;
}

// Half-size copies keep a character near 80 MB instead of 300, which matters on small graphics cards.
const small = map => { const im = map.image, c = document.createElement('canvas'); c.width = Math.min(1024, im.width); c.height = Math.min(1024, im.height); const x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(im, 0, 0, c.width, c.height); const t = new T.CanvasTexture(c); t.flipY = map.flipY; t.wrapS = map.wrapS; t.wrapT = map.wrapT; t.channel = map.channel; return t; };
function register(mesh, cat, color, map, src, overlay) {
  const t = map || null; if (t) { t.colorSpace = T.NoColorSpace; t.needsUpdate = true; t.anisotropy = 4; }
  mesh.userData.pass = {
    albedo: new T.MeshBasicMaterial({color, map: t, transparent: !!src?.transparent, alphaTest: src?.alphaTest || 0, side: src?.side ?? T.DoubleSide, depthWrite: src?.depthWrite ?? true}),
    normal: overlay ? null : t && cat === 'cloth' ? cutMat(t) : nMat, shade: overlay ? null : sMat, id: overlay ? null : ids[cat]};
  mesh.castShadow = !overlay && cat !== 'face'; mesh.receiveShadow = !overlay; mesh.frustumCulled = false;
}
export const paint = (m, color) => register(m, 'env', new T.Color(color));
export function box(w, h, d, color, x, y, z, cat = 'env', map) {
  const m = new T.Mesh(new T.BoxGeometry(w, h, d)); m.position.set(x, y, z); register(m, cat, new T.Color(color), map); return m;
}

const PART = {hair: /HAIR/, top: /Tops/, bottom: /Bottoms/, shoes: /Shoes/, neck: /AccessoryNeck/, eyes: /EyeIris/, skin: /SKIN/};
// tint: {hair, top, bottom, shoes, neck, eyes, skin: '#rrggbb', height: .8-1.12, age: 'child'|'teen'|'adult'}; base: facts about the model file.
export async function loadChar(name, tint = {}, base = {}) {
  const age = tint.age || base.age || 'teen', male = !!base.male, grown = age !== 'child';
  const L = new GLTFLoader(); L.register(p => new VRMLoaderPlugin(p));
  const gltf = await L.loadAsync('/models/' + name + '.vrm'), vrm = gltf.userData.vrm; VRMUtils.rotateVRM0(vrm);
  const meshes = []; vrm.scene.traverse(o => o.isMesh && meshes.push(o));
  vrm.scene.updateMatrixWorld(true);
  const irisY = [], irisX = [], done = new Set();
  for (const m of meshes) {
    const src = Array.isArray(m.material) ? m.material[0] : m.material, n = src.name;
    if (/EyeExtra/.test(n)) { m.visible = false; m.userData.dead = 1; continue; }
    const overlay = /Mouth|Eyeline|Eyelash|Brow|Highlight/.test(n);
    const cat = /EyeIris|EyeWhite/.test(n) ? 'eye' : /Face_00_SKIN/.test(n) ? 'face' : /HAIR/.test(n) && !base.clip?.test(n) ? 'hair' : /CLOTH|HAIR/.test(n) ? 'cloth' : 'skin';
    const key = Object.keys(PART).find(k => tint[k] && PART[k].test(n)) , solid = key && !(key === 'hair' && cat !== 'hair') ? tint[key] : null;
    register(m, cat, (solid ? new T.Color(key === 'skin' ? solid : 0xffffff) : /Brow|Eyeline|Eyelash/.test(n) ? new T.Color(0x1a1420) : cat === 'hair' && src.color ? src.color.clone() : new T.Color(0xffffff)), solid && key !== 'skin' && src.map ? repaint(src.map, solid, cat === 'cloth' && base.shirt) : src.map && small(src.map), src, overlay);
    if (/EyeIris/.test(n)) { const g = m.geometry, ix = g.index; for (let i = 0; i < ix.count; i++) { irisY.push(g.attributes.position.getY(ix.getX(i))); irisX.push(Math.abs(g.attributes.position.getX(ix.getX(i)))); } }
  }
  for (const m of meshes) for (const x of [m.material].flat()) for (const v of Object.values(x)) if (v?.isTexture) v.image?.close?.();
  // Drop the single loose strand on top; thicken the brows.
  if (base.trim) { const top = meshes.filter(m => /^Hair/.test(m.name)).map(m => { const p = m.geometry.attributes.position, ix = m.geometry.index; let y = -9; for (let i = 0; i < ix.count; i++) y = Math.max(y, p.getY(ix.getX(i))); return [y, m]; }).sort((a, b) => b[0] - a[0]); for (let i = 0; i < base.trim; i++) { top[i][1].visible = false; top[i][1].userData.dead = 1; delete top[i][1].userData.pass; } }
  for (const m of meshes) if (m.userData.pass && /Brow/.test((Array.isArray(m.material) ? m.material[0] : m.material).name)) { const p = m.geometry.attributes.position, S = new Set(m.geometry.index.array); let c = 0; S.forEach(i => c += p.getY(i)); c /= S.size; S.forEach(i => p.setY(i, c - .003 + (p.getY(i) - c) * 1.9)); }
  // Adult proportions: longer lower face, slightly smaller head. Round off face normals so shadows fall in clean shapes.
  const mean = a => a.reduce((x, y) => x + y, 0) / a.length, eye = mean(irisY), ex = mean(irisX);
  // Webtoon eyes: narrower, lower lids, brows close. A soft bump pulls everything around each eye inwards, blink shapes included.
  const lids = grown ? (male ? [.86, .68] : [.88, .76]) : [.97, .95], bump = (x, y) => { const r = Math.hypot((x - ex) / .034, (y - eye) / .03), k = 1 - Math.min(1, Math.max(0, (r - .8) / .9)); return k * k * (3 - 2 * k); };
  for (const m of meshes) if (/^Face/.test(m.name)) {
    const p = m.geometry.attributes.position, nn = m.geometry.attributes.normal;
    if (done.has(p)) continue; done.add(p);
    const hc = V(0, eye + .01, 0); let zs = 0; for (let i = 0; i < p.count; i++) zs += p.getZ(i); const zf = Math.sign(zs);
    for (let i = 0; i < p.count; i++) {
      const y = p.getY(i), d = eye - .012 - y;
      const v = V(p.getX(i), y, p.getZ(i) + zf * .035).sub(hc).normalize(), q = V(nn.getX(i), nn.getY(i), nn.getZ(i)).lerp(v, .72).normalize(); nn.setXYZ(i, q.x, q.y, q.z);
      if (d > 0 && grown) { const k = Math.min(1, d / .07), j = Math.max(0, (d - .035) / .04); p.setY(i, y - k * (male ? .02 : .015)); p.setX(i, p.getX(i) * (1 - (male ? .03 : .06) * k - .07 * Math.min(1, j))); }
      const x0 = p.getX(i), y0 = p.getY(i), sg = Math.sign(x0) || 1, b = bump(Math.abs(x0), y0), fx = 1 + (lids[0] - 1) * b, fy = 1 + (lids[1] - 1) * b;
      if (b > 0) { p.setX(i, sg * (ex + (Math.abs(x0) - ex) * fx)); p.setY(i, eye + (y0 - eye) * fy); for (const mt of m.geometry.morphAttributes.position || []) { mt.setX(i, mt.getX(i) * fx); mt.setY(i, mt.getY(i) * fy); } }
    }
  }
  // About 7.5 to 8 heads tall, thicker neck, wider shoulders and longer legs for grown characters.
  const h = vrm.humanoid, raw = k => h.getRawBoneNode(k), hs = grown ? (male ? .85 : .86) : 1.02, nk = grown ? (male ? 1.2 : 1.04) : 1;
  raw('neck').scale.set(nk, 1.04, nk); raw('head').scale.set(hs / nk, hs / 1.04, hs / nk);
  if (grown) { for (const s of ['left', 'right']) { raw(s + 'UpperArm').position.x *= male ? 1.28 : 1.04; for (const l of ['LowerLeg', 'Foot']) raw(s + l).position.y *= 1.05; } if (male) { raw('chest')?.scale.set(1.07, 1, 1.06); raw('neck').scale.set(nk / 1.07, 1.04, nk / 1.06); } vrm.scene.position.y += .042; }
  // Anger lives in the brows and eyes. The stock angry mouth inks into a black bar.
  const an = vrm.expressionManager.getExpression('angry'), ab = an?.binds[0], D = gltf.parser.json.meshes.map(m => m.primitives[0].extras?.targetNames || m.extras?.targetNames || []).find(n => n.some(k => k.endsWith('BRW_Angry')));
  if (D) { const f = e => D.findIndex(k => k.endsWith(e)); if (f('BRW_Angry') >= 0) { an.deleteBind(ab); for (const [e, w] of [['BRW_Angry', 1], ['EYE_Angry', 1]]) if (f(e) >= 0) an.addBind(new ab.constructor({primitives: ab.primitives, index: f(e), weight: w})); } }
  const root = new T.Group(); root.add(vrm.scene);
  vrm.scene.scale.setScalar((tint.height || 1) * (age === 'child' ? .74 : 1));
  return {name, vrm, root, meshes, bone: k => h.getNormalizedBoneNode(k)};
}

// Point a limb in a direction given relative to a character that faces +Z.
const CH = {UpperArm: 'LowerArm', LowerArm: 'Hand', UpperLeg: 'LowerLeg', LowerLeg: 'Foot'};
export function pose(c, P) {
  const h = c.vrm.humanoid; h.resetNormalizedPose();
  const E = (k, r) => { const b = c.bone(k); if (b) b.rotation.set(-r[0], r[1], -r[2]); };
  for (const k in P) if (Array.isArray(P[k]) && c.bone(k) && !/Arm|Leg/.test(k)) E(k, P[k]);
  if (P.y) c.bone('hips').position.y += P.y;
  const top = c.bone('hips').parent; top.updateMatrixWorld(true); const inv = top.getWorldQuaternion(new T.Quaternion()).invert();
  for (const s of ['left', 'right']) for (const l of ['UpperArm', 'LowerArm', 'UpperLeg', 'LowerLeg']) {
    const d = P[s + l]; if (!d) continue; const b = c.bone(s + l), ch = c.bone(s + CH[l]); b.rotation.set(0, 0, 0);
    top.updateMatrixWorld(true); const pq = inv.clone().multiply(b.parent.getWorldQuaternion(new T.Quaternion())).invert();
    b.quaternion.setFromUnitVectors(ch.position.clone().normalize(), V(-d[0], d[1], -d[2]).normalize().applyQuaternion(pq));
    if (d[3]) b.quaternion.multiply(new T.Quaternion().setFromAxisAngle(ch.position.clone().normalize(), d[3]));
  }
  for (const s of ['left', 'right']) { const F = P[s + 'Fist'] ?? .25, f = Array.isArray(F) ? F[1] : F, g = s === 'left' ? 1 : -1;
    for (const [q, n] of ['Index', 'Middle', 'Ring', 'Little'].entries()) for (const [i, j] of ['Proximal', 'Intermediate', 'Distal'].entries()) { const b = c.bone(s + n + j); if (b) b.rotation.z = g * (Array.isArray(F) ? F[q] : F) * [1.45, 1.6, 1][i]; }
    const a = c.bone(s + 'ThumbProximal') , t2 = c.bone(s + 'ThumbDistal'); a?.rotation.set(0, g * f, 0); t2?.rotation.set(0, g * f * 1.3, 0); c.bone(s + 'ThumbMetacarpal')?.rotation.set(0, g * f * .5, 0); }
}
export function face(c, ex) { const m = c.vrm.expressionManager; for (const k of Object.keys(m.expressionMap)) m.setValue(k, ex[k] || 0); }
export function settle(c, wind = [0, 0, 0], steps = 50, dt = 1 / 30) {
  c.root.updateMatrixWorld(true); const sb = c.vrm.springBoneManager, w = V(...wind), p = w.length();
  sb?.joints.forEach(j => { j.settings.gravityPower = p; if (p) j.settings.gravityDir.copy(w).normalize(); });
  for (let i = 0; i < steps; i++) c.vrm.update(dt);
}

const quad = new T.Mesh(new T.PlaneGeometry(2, 2)), qScene = new T.Scene().add(quad), qCam = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1);
quad.frustumCulled = false;
const ink = new T.ShaderMaterial({depthTest: false, depthWrite: false, blending: T.NoBlending, uniforms: Object.fromEntries('A N S I D px w shade shadeSkin rimC rimDir rimW grade line th hatch paint amb near fogC fog glow eyeC band'.split(' ').map(k => [k, {value: null}])),
  vertexShader: 'varying vec2 v;void main(){v=uv;gl_Position=vec4(position.xy,0.,1.);}',
  fragmentShader: `precision highp float;varying vec2 v;uniform sampler2D A,N,S,I,D;uniform vec2 px,rimDir;uniform float w,rimW,line,th,hatch,paint,fog;uniform vec3 shade,shadeSkin,rimC,grade,amb,fogC,eyeC;uniform float glow,band;
float ld(vec2 u){float z=texture2D(D,u).x*2.-1.;return 2.*${NEAR}*${FAR.toFixed(1)}/(${(FAR + NEAR).toFixed(3)}-z*${(FAR - NEAR).toFixed(3)});}
float hs(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float ns(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(hs(i),hs(i+vec2(1,0)),f.x),mix(hs(i+vec2(0,1)),hs(i+1.),f.x),f.y);}
int cat(vec2 u){return int(texture2D(I,u).r*8.+.5);}
vec4 kuwa(vec2 u,float r){vec4 best=vec4(0);float mv=1e9;for(int k=0;k<4;k++){vec2 s=vec2(k==0||k==3?-1.:1.,k<2?-1.:1.);vec3 m=vec3(0),q=vec3(0);float n=0.;for(int i=0;i<4;i++)for(int j=0;j<4;j++){vec4 c=texture2D(A,u+s*vec2(i,j)*px*r);if(c.a<.5)continue;m+=c.rgb;q+=c.rgb*c.rgb;n+=1.;}if(n<1.)continue;m/=n;q=abs(q/n-m*m);float e=q.r+q.g+q.b;if(e<mv){mv=e;best=vec4(m,1);}}return best;}
void main(){
 vec4 a=texture2D(A,v);int c=cat(v);float d=ld(v);vec2 fp=v/px;
 float wob=.55+.9*ns(fp/(26.*w));float o=line*w*wob;
 float big=0.,small=0.;vec3 n=texture2D(N,v).xyz*2.-1.;
 for(int i=0;i<8;i++){float t=float(i)*.7854;vec2 u=v+vec2(cos(t),sin(t))*px*o;float e=ld(u);float dz=abs(e-d)/min(e,d);
  if(dz>.075)big=1.;int k=cat(u);if(k!=c&&k!=7&&c!=7&&k!=5&&c!=5)small=max(small,(c==0||k==0)?0.:1.);
  vec3 m=texture2D(N,v+vec2(cos(t),sin(t))*px*o*.6).xyz*2.-1.;float lim=(c==2||c==5)?-9.:c==3?.05:c==4?.38:c==1?.3:.55;if(dot(m,n)<lim&&dz<.075)small=max(small,.8);
  if(dz>(c==3?.02:.03)&&d<e&&c!=6&&c!=5&&c!=2)small=max(small,.85);}
 if(a.a<.02&&big<.5){gl_FragColor=vec4(0);return;}
 if(a.a<.02){gl_FragColor=vec4(.05,.045,.08,1.);return;}
 vec3 col=(c==4||c==3)&&paint>0.?mix(a.rgb,kuwa(v,paint*w).rgb,.85):a.rgb;
 if(c==7){gl_FragColor=vec4(mix(mix(col,vec3(.05,.045,.12),big*.7),fogC,1.-exp(-fog*d*.8)),1.);return;}
 float l=texture2D(S,v).r;float jit=(ns(fp/(9.*w))-.5)*.09;float tt=(c==2||c==5)?th*.5:th;
 float lit=smoothstep(tt-.02,tt+.02,l+(c==2?0.:jit));float hi=0.;
 vec3 sh=(c==1||c==2||c==5)?shadeSkin:shade;vec3 dark=col*sh+amb*(1.-col)*.35;
 float deep=smoothstep(.30,.26,n.y*.5+.5+jit)*float(c==4||c==1);
 dark=mix(dark,dark*.55,deep);
 vec3 r=mix(dark,col*grade,lit);
 // one crisp band of light across the strands
 if(c==3){float hb=abs(n.y-.42-(ns(vec2(fp.x/(5.*w),fp.y/(60.*w)))-.5)*.42);r=mix(r,col*1.5*grade+rimC*.2+.04,band*step(hb,.05+.07*ns(fp/(12.*w)))*(.3+.7*lit));}
 if(c==5&&glow>0.)r=mix(r,eyeC*(.45+1.5*dot(col,vec3(.33))),glow);
 
 // brush hatching where the form turns into shadow
 float edge=(1.-lit)*smoothstep(tt-.34,tt-.02,l+jit*2.);float hl=abs(fract((fp.x*.7+fp.y)/(7.*w)+ns(fp/(30.*w))*1.2)-.5)*2.;
 if(c==4)r=mix(r,r*.45,hatch*edge*smoothstep(.55,.75,hl));
 // crisp rim light found from the depth gap beside the figure
 if(c!=6&&c!=5){float e=ld(v+rimDir*px*rimW*w*(c==2?.55:1.)*(.6+.7*ns(fp/(40.*w))));if((e-d)>.07)r=mix(r,rimC,c==2?.75:.92);}
 float ln=max(big,small);vec3 lc=big>.5?vec3(.05,.045,.08):(c==1||c==2)?vec3(.32,.12,.12):vec3(.06,.055,.09);
 r=mix(r,lc,ln*(c==6?.8:1.));
 r=mix(r,fogC,c==6?1.-exp(-fog*d):0.);
 if(glow>0.&&c!=5){float e=0.;for(int i=0;i<12;i++)for(int j=1;j<4;j++){float t=float(i)*.5236;e+=cat(v+vec2(cos(t),sin(t))*px*w*float(j)*13.)==5?1./float(j):0.;}r+=eyeC*glow*min(.55,e*.07);}
 gl_FragColor=vec4(r,1.);}`});

let RT, key = '';
function targets(W, H) { const k = W + 'x' + H; if (k === key) return; key = k; if (RT) Object.values(RT).forEach(r => r.dispose()); const o = {minFilter: T.LinearFilter, magFilter: T.LinearFilter};
  RT = {albedo: new T.WebGLRenderTarget(W, H, o), normal: new T.WebGLRenderTarget(W, H, {...o, depthTexture: new T.DepthTexture(W, H, T.UnsignedIntType)}), shade: new T.WebGLRenderTarget(W, H, o), id: new T.WebGLRenderTarget(W, H, {minFilter: T.NearestFilter, magFilter: T.NearestFilter})}; }

export function drawLayer(objs, cam, L, w, h, ss = 2) {
  const r = renderer(), W = Math.round(w * ss), H = Math.round(h * ss); r.setSize(W, H, false); targets(W, H);
  const c = new T.PerspectiveCamera(cam.fov, w / h, NEAR, FAR); c.position.set(...cam.pos); c.up.set(Math.sin(cam.roll || 0), Math.cos(cam.roll || 0), 0); c.lookAt(...cam.at); c.updateMatrixWorld(true);
  const s = new T.Scene(); objs.forEach(o => s.add(o)); const sun = new T.DirectionalLight(0xffffff, Math.PI), f = V(...(L.focus || cam.at));
  sun.position.copy(f).add(V(...L.dir).normalize().multiplyScalar(6)); sun.target.position.copy(f); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.normalBias = .012; sun.shadow.bias = -.0004; sun.shadow.radius = 1;
  Object.assign(sun.shadow.camera, {left: -1.6, right: 1.6, top: 1.6, bottom: -1.6, near: .1, far: 14}); s.add(sun, sun.target);
  const ms = []; s.traverse(o => o.isMesh && !o.userData.dead && ms.push(o));
  for (const p of ['albedo', 'normal', 'shade', 'id']) { for (const m of ms) { const x = m.userData.pass?.[p]; m.visible = !!x; if (x) m.material = x; }
    r.setRenderTarget(RT[p]); r.setClearColor(p === 'normal' ? 0x8080ff : 0, 0); r.clear(); r.render(s, c); }
  const C = x => { const k = new T.Color(x); return V(k.r, k.g, k.b); }, u = ink.uniforms, set = (k, v) => u[k].value = v;
  set('A', RT.albedo.texture); set('N', RT.normal.texture); set('S', RT.shade.texture); set('I', RT.id.texture); set('D', RT.normal.depthTexture); set('px', new T.Vector2(1 / W, 1 / H)); set('w', ss * w / 1080);
  set('shade', C(L.shade)); set('shadeSkin', C(L.skin)); set('rimC', C(L.rim)); set('rimDir', new T.Vector2(...L.rimDir).normalize()); set('rimW', L.rimW ?? 9); set('grade', C(L.grade || '#ffffff')); set('line', L.line ?? 2.4); set('th', L.th ?? .35); set('hatch', L.hatch ?? .5); set('paint', L.paint ?? 1.3); set('amb', C(L.amb || '#000000')); set('fogC', C(L.fogC || '#000000')); set('fog', L.fog || 0); set('glow', L.glow || 0); set('eyeC', C(L.eyeC || '#ffffff')); set('band', L.band ?? .8);
  quad.material = ink; r.setRenderTarget(null); r.setClearColor(0, 0); r.clear(); r.render(qScene, qCam);
  const o = document.createElement('canvas'); o.width = w; o.height = h; const x = o.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(r.domElement, 0, 0, w, h); return o;
}
export function drop(c) { for (const m of c.meshes) for (const x of Object.values(m.userData.pass || {})) if (x && x !== nMat && x !== sMat && !Object.values(ids).includes(x)) { x.map?.dispose(); x.dispose(); } VRMUtils.deepDispose(c.vrm.scene); }
