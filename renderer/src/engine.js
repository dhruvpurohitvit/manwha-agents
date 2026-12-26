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

function register(mesh, cat, color, map, src, overlay) {
  const t = map ? map.clone() : null; if (t) { t.colorSpace = T.NoColorSpace; t.needsUpdate = true; t.anisotropy = 4; }
  mesh.userData.pass = {
    albedo: new T.MeshBasicMaterial({color, map: t, transparent: !!src?.transparent, alphaTest: src?.alphaTest || 0, side: src?.side ?? T.DoubleSide, depthWrite: src?.depthWrite ?? true}),
    normal: overlay ? null : nMat, shade: overlay ? null : sMat, id: overlay ? null : ids[cat]};
  mesh.castShadow = !overlay && cat !== 'face'; mesh.receiveShadow = !overlay; mesh.frustumCulled = false;
}
export function box(w, h, d, color, x, y, z, cat = 'env', map) {
  const m = new T.Mesh(new T.BoxGeometry(w, h, d)); m.position.set(x, y, z); register(m, cat, new T.Color(color), map); return m;
}

export async function loadChar(name, tint = {}) {
  const L = new GLTFLoader(); L.register(p => new VRMLoaderPlugin(p));
  const gltf = await L.loadAsync('/models/' + name + '.vrm'), vrm = gltf.userData.vrm; VRMUtils.rotateVRM0(vrm);
  const meshes = []; vrm.scene.traverse(o => o.isMesh && meshes.push(o));
  vrm.scene.updateMatrixWorld(true);
  const irisY = [], done = new Set();
  for (const m of meshes) {
    const src = Array.isArray(m.material) ? m.material[0] : m.material, n = src.name;
    if (/EyeExtra/.test(n)) { m.visible = false; m.userData.dead = 1; continue; }
    const overlay = /Mouth|Eyeline|Eyelash|Brow|Highlight/.test(n);
    const cat = /EyeIris|EyeWhite/.test(n) ? 'eye' : /Face_00_SKIN/.test(n) ? 'face' : /HAIR/.test(n) ? 'hair' : /CLOTH/.test(n) ? 'cloth' : 'skin';
    const key = Object.keys(tint).find(k => n.includes(k));
    register(m, cat, (key ? new T.Color(tint[key]) : /Brow|Eyeline|Eyelash/.test(n) ? new T.Color(0x1a1420) : cat === 'hair' && src.color ? src.color.clone() : new T.Color(0xffffff)), src.map, src, overlay);
    if (/EyeIris/.test(n)) { const g = m.geometry, ix = g.index; for (let i = 0; i < ix.count; i++) irisY.push(g.attributes.position.getY(ix.getX(i))); }
  }
  // Drop the single loose strand on top; thicken the brows.
  if (tint.trim) { const top = meshes.filter(m => /^Hair/.test(m.name)).map(m => { const p = m.geometry.attributes.position, ix = m.geometry.index; let y = -9; for (let i = 0; i < ix.count; i++) y = Math.max(y, p.getY(ix.getX(i))); return [y, m]; }).sort((a, b) => b[0] - a[0]); for (let i = 0; i < tint.trim; i++) { top[i][1].visible = false; top[i][1].userData.dead = 1; delete top[i][1].userData.pass; } }
  for (const m of meshes) if (m.userData.pass && /Brow/.test((Array.isArray(m.material) ? m.material[0] : m.material).name)) { const p = m.geometry.attributes.position, S = new Set(m.geometry.index.array); let c = 0; S.forEach(i => c += p.getY(i)); c /= S.size; S.forEach(i => p.setY(i, c - .003 + (p.getY(i) - c) * 1.9)); }
  // Adult proportions: longer lower face, slightly smaller head. Round off face normals so shadows fall in clean shapes.
  const eye = irisY.reduce((a, b) => a + b, 0) / irisY.length;
  for (const m of meshes) if (/^Face/.test(m.name)) {
    const p = m.geometry.attributes.position, nn = m.geometry.attributes.normal;
    if (done.has(p)) continue; done.add(p);
    const hc = V(0, eye + .01, 0); let zs = 0; for (let i = 0; i < p.count; i++) zs += p.getZ(i); const zf = Math.sign(zs);
    for (let i = 0; i < p.count; i++) {
      const y = p.getY(i), d = eye - .012 - y;
      const v = V(p.getX(i), y, p.getZ(i) + zf * .035).sub(hc).normalize(), q = V(nn.getX(i), nn.getY(i), nn.getZ(i)).lerp(v, .72).normalize(); nn.setXYZ(i, q.x, q.y, q.z);
      if (d > 0) { const k = Math.min(1, d / .07); p.setY(i, y - k * .011); p.setX(i, p.getX(i) * (1 - .05 * k)); }
    }
  }
  const h = vrm.humanoid; h.getRawBoneNode('head').scale.setScalar(tint.head || .9);
  // Anger lives in the brows and eyes. The stock angry mouth inks into a black bar.
  const an = vrm.expressionManager.getExpression('angry'), ab = an?.binds[0], D = gltf.parser.json.meshes.map(m => m.primitives[0].extras?.targetNames || m.extras?.targetNames || []).find(n => n.some(k => k.endsWith('BRW_Angry')));
  if (D) { const f = e => D.findIndex(k => k.endsWith(e)); if (f('BRW_Angry') >= 0) { an.deleteBind(ab); for (const [e, w] of [['BRW_Angry', 1], ['EYE_Angry', 1]]) if (f(e) >= 0) an.addBind(new ab.constructor({primitives: ab.primitives, index: f(e), weight: w})); } }
  const root = new T.Group(); root.add(vrm.scene);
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
  for (const s of ['left', 'right']) { const f = P[s + 'Fist'] ?? .25, g = s === 'left' ? 1 : -1;
    for (const n of ['Index', 'Middle', 'Ring', 'Little']) for (const [i, j] of ['Proximal', 'Intermediate', 'Distal'].entries()) { const b = c.bone(s + n + j); if (b) b.rotation.z = g * f * [1.45, 1.6, 1][i]; }
    const a = c.bone(s + 'ThumbProximal') , t2 = c.bone(s + 'ThumbDistal'); if (a) a.rotation.set(f * .5, -g * f * .35, g * f * .3); if (t2) t2.rotation.set(0, -g * f * 1.3, 0); }
}
export function face(c, ex) { const m = c.vrm.expressionManager; for (const k of Object.keys(m.expressionMap)) m.setValue(k, ex[k] || 0); }
export function settle(c, wind = [0, 0, 0], steps = 50, dt = 1 / 30) {
  c.root.updateMatrixWorld(true); const sb = c.vrm.springBoneManager, w = V(...wind), p = w.length();
  sb?.joints.forEach(j => { j.settings.gravityPower = p; if (p) j.settings.gravityDir.copy(w).normalize(); });
  for (let i = 0; i < steps; i++) c.vrm.update(dt);
}

const quad = new T.Mesh(new T.PlaneGeometry(2, 2)), qScene = new T.Scene().add(quad), qCam = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1);
quad.frustumCulled = false;
const ink = new T.ShaderMaterial({depthTest: false, depthWrite: false, blending: T.NoBlending, uniforms: Object.fromEntries('A N S I D px w shade shadeSkin rimC rimDir rimW grade line th hatch paint amb near fogC fog'.split(' ').map(k => [k, {value: null}])),
  vertexShader: 'varying vec2 v;void main(){v=uv;gl_Position=vec4(position.xy,0.,1.);}',
  fragmentShader: `precision highp float;varying vec2 v;uniform sampler2D A,N,S,I,D;uniform vec2 px,rimDir;uniform float w,rimW,line,th,hatch,paint,fog;uniform vec3 shade,shadeSkin,rimC,grade,amb,fogC;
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
 vec3 r=mix(dark,col*grade,lit);r+=hi*.05*grade;
 
 // brush hatching where the form turns into shadow
 float edge=(1.-lit)*smoothstep(tt-.34,tt-.02,l+jit*2.);float hl=abs(fract((fp.x*.7+fp.y)/(7.*w)+ns(fp/(30.*w))*1.2)-.5)*2.;
 if(c==4)r=mix(r,r*.45,hatch*edge*smoothstep(.55,.75,hl));
 // crisp rim light found from the depth gap beside the figure
 if(c!=6&&c!=5){float e=ld(v+rimDir*px*rimW*w*(c==2?.55:1.)*(.6+.7*ns(fp/(40.*w))));if((e-d)>.07)r=mix(r,rimC,c==2?.75:.92);}
 float ln=max(big,small);vec3 lc=big>.5?vec3(.05,.045,.08):(c==1||c==2)?vec3(.32,.12,.12):vec3(.06,.055,.09);
 r=mix(r,lc,ln*(c==6?.8:1.));
 r=mix(r,fogC,c==6?1.-exp(-fog*d):0.);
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
  set('shade', C(L.shade)); set('shadeSkin', C(L.skin)); set('rimC', C(L.rim)); set('rimDir', new T.Vector2(...L.rimDir).normalize()); set('rimW', L.rimW ?? 9); set('grade', C(L.grade || '#ffffff')); set('line', L.line ?? 2.4); set('th', L.th ?? .35); set('hatch', L.hatch ?? .5); set('paint', L.paint ?? 1.3); set('amb', C(L.amb || '#000000')); set('fogC', C(L.fogC || '#000000')); set('fog', L.fog || 0);
  quad.material = ink; r.setRenderTarget(null); r.setClearColor(0, 0); r.clear(); r.render(qScene, qCam);
  const o = document.createElement('canvas'); o.width = w; o.height = h; const x = o.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(r.domElement, 0, 0, w, h); return o;
}
// The same picture without any finish, for an honest comparison.
export function drawPlain(objs, cam, w, h) {
  const r = renderer(); r.setSize(w, h, false); const c = new T.PerspectiveCamera(cam.fov, w / h, NEAR, FAR); c.position.set(...cam.pos); c.up.set(Math.sin(cam.roll || 0), Math.cos(cam.roll || 0), 0); c.lookAt(...cam.at); const s = new T.Scene(); objs.forEach(o => s.add(o)); s.background = new T.Color(0x9aa0a8);
  s.traverse(o => { if (o.isMesh && !o.userData.dead && o.userData.pass) { o.visible = true; o.material = o.userData.pass.albedo; } }); r.setRenderTarget(null); r.render(s, c);
  const o = document.createElement('canvas'); o.width = w; o.height = h; o.getContext('2d').drawImage(r.domElement, 0, 0); return o;
}
