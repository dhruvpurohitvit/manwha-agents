"""Turns one flat painted panel into a manhwa shot: layers from the picture, a camera, and a shader that draws every frame."""
from __future__ import annotations
import math, os, subprocess, sys, threading, time, zlib
from functools import lru_cache
from pathlib import Path
import cv2, numpy as np
from . import MODELS, read_image, write_image
from .lettering import bubble, sound_word
from .schemas import PanelBlueprint

DEPTH, MATTE, FILL = (MODELS / f for f in ("depth/model_quantized.onnx", "matte/birefnet_lite.onnx", "fill/inpainting_lama_2025jan.onnx"))
MEAN, STD = np.float32([.485, .456, .406]), np.float32([.229, .224, .225])
GAP = {"wide": .18, "medium": .34, "over_shoulder": .42, "close": .42, "extreme_close": .2, "action": .42}  # how far the figure stands in front; small when feet touch the ground
TICKS = 60000  # one time base for 24, 30 and 60 frames a second
_think, _open = threading.Lock(), threading.Lock()


# ---- layers: made once per picture, on the processor, so the graphics card keeps painting ----
def _run(model: Path, *inputs) -> np.ndarray:
    """Load, use, let go: the painter's weights also wait in normal memory."""
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.enable_cpu_mem_arena, o.log_severity_level, o.intra_op_num_threads = False, 3, max(1, (os.cpu_count() or 2) // 2)
    s = ort.InferenceSession(str(model), o, providers=["CPUExecutionProvider"])
    return s.run(None, {i.name: x for i, x in zip(s.get_inputs(), inputs)})[0].squeeze()


def _tensor(im: np.ndarray, side: int) -> np.ndarray:
    x = cv2.resize(im, (side, side), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32) / 255
    return ((x - MEAN) / STD).transpose(2, 0, 1)[None]


def _matte(im: np.ndarray) -> np.ndarray:
    a = cv2.resize(1 / (1 + np.exp(-_run(MATTE, _tensor(im, 768)).astype(np.float32))), im.shape[1::-1])
    a = np.clip((a - .2) / .6, 0, 1)
    n, lab, st, _ = cv2.connectedComponentsWithStats((a > .5).astype(np.uint8))
    for i in range(1, n):  # crumbs would float in front of the background
        if st[i, cv2.CC_STAT_AREA] < .004 * a.size:
            a[cv2.dilate((lab == i).astype(np.uint8), np.ones((9, 9))) > 0] = 0
    return a if .01 < (a > .5).mean() < .93 else np.zeros_like(a)


def _behind(im: np.ndarray, hole: np.ndarray) -> np.ndarray:
    """Paint what the figure hides. LaMa carries lines and textures on; OpenCV only smears, but always works."""
    h, w = im.shape[:2]
    if FILL.is_file():
        x = cv2.resize(im, (512, 512), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 255
        y = _run(FILL, x, (cv2.resize(hole, (512, 512), interpolation=cv2.INTER_AREA) > 0).astype(np.float32)[None, None]).transpose(1, 2, 0)[..., ::-1]
        y = np.clip(y * (255 if y.max() < 2 else 1), 0, 255).astype(np.uint8)
    else:
        y = cv2.inpaint(cv2.resize(im, (w // 2, h // 2)), cv2.resize(hole, (w // 2, h // 2), interpolation=cv2.INTER_NEAREST), 5, cv2.INPAINT_TELEA)
    m = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 1.5)[..., None]
    return (cv2.resize(y, (w, h), interpolation=cv2.INTER_CUBIC) * m + im * (1 - m)).astype(np.uint8)


def layers(picture) -> dict[str, np.ndarray]:
    """back (picture without the figure), matte, and near (0 far .. 1 near) of the back and of the figure."""
    raw = Path(picture).read_bytes()
    have = "".join("01"[f.is_file()] for f in (DEPTH, MATTE, FILL))
    f = Path(picture).with_suffix(f".{zlib.crc32(raw):08x}-{have}.npz")
    if not f.is_file():
        with _think:  # one picture at a time: each model needs about 1 GB
            if not f.is_file():
                im = read_image(picture)[..., :3]
                h, w = im.shape[:2]
                matte = _matte(im) if MATTE.is_file() else np.zeros((h, w), np.float32)
                hole = cv2.dilate((matte > .03).astype(np.uint8), np.ones((max(5, w // 110),) * 2))
                back = _behind(im, hole) if hole.any() else im
                near = np.full((2, h, w), .5, np.float32)
                if DEPTH.is_file():
                    d = cv2.resize(_run(DEPTH, _tensor(im, 518)), (w // 4, h // 4))
                    for i, keep in enumerate((cv2.resize(hole, (w // 4, h // 4)) == 0, cv2.resize(matte, (w // 4, h // 4)) > .6)):
                        if keep.sum() < 50:
                            continue
                        lo, hi = np.percentile(d[keep], (2, 98))
                        x = (np.clip((d - lo) / (hi - lo + 1e-6), 0, 1) * 255).astype(np.uint8)
                        x = cv2.inpaint(x, (~keep).astype(np.uint8), 3, cv2.INPAINT_TELEA) if not keep.all() else x
                        near[i] = cv2.resize(cv2.GaussianBlur(x, (0, 0), w / 400), (w, h)) / 255.
                tmp = f.with_suffix(f".{os.getpid()}.tmp")
                with open(tmp, "wb") as o:
                    np.savez(o, back=back, matte=(matte * 255).astype(np.uint8), near=(near * 255).astype(np.uint8))
                tmp.replace(f)
    with np.load(f) as z:
        return {k: z[k] for k in z.files}


# ---- timing: what happens in each frame, the same for both ways of drawing ----
def ease(t: float) -> float:
    t = min(1, max(0, t))
    return 3 * (1 - t) ** 2 * t * .22 + 3 * (1 - t) * t * t * .92 + t ** 3


def camera(kind: str, t: float, sec: float) -> tuple[float, float, float, float]:
    """x, y (fraction of width), zoom, roll in degrees. The hand that holds the camera is never quite still."""
    e, s = ease(t), t * sec
    x, y = .0016 * math.sin(s * 1.3) + .0008 * math.sin(s * 2.9 + 1), .0014 * math.sin(s * 1.7 + 2)
    if kind == "dolly_in":
        return x, y, 1 + .11 * e, 0
    if kind == "dolly_out":
        return x, y, 1.11 - .11 * e, 0
    if kind in ("pan_left", "pan_right"):
        return x + (.035 - .07 * e) * (1 if kind == "pan_left" else -1), y, 1 + .03 * e, 0
    if kind == "whip_pan":
        return x - .12 * math.exp(-s * 13), y, 1 + .05 * e, 0
    if kind == "dutch_tilt":
        return x, y, 1 + .07 * e, .8 - 3.2 * e
    k = math.exp(-s * 5)  # impact_shake: a punch that dies away
    return x + .013 * k * math.sin(s * 71), y + .011 * k * math.sin(s * 93 + 1), 1 + .05 * e + .1 * k, 1.1 * k * math.sin(s * 57)


def loudness(voice, rate: int, n: int, fps: int) -> np.ndarray:
    env = np.zeros(n)
    if voice is not None and len(voice):
        for i in range(n):
            a = voice[int(i / fps * rate):int((i + 1) / fps * rate)]
            env[i] = np.sqrt((a ** 2).mean()) if len(a) else 0
        env /= np.percentile(env, 97) or 1
    return env


def timeline(p: PanelBlueprint, n: int, fps: int, voice=None, rate: int = 24000, fade: str = "") -> list[dict]:
    sec, rng, env = n / fps, np.random.default_rng(p.seed), loudness(voice, rate, n, fps)
    talks = p.line and p.speaker != "narrator" and p.delivery in ("speech", "shout", "whisper")
    hit = p.camera == "impact_shake" or p.sfx == "impact" or p.peak
    blinks = [b for b in np.arange(rng.uniform(.5, 1.6), sec - .2, rng.uniform(2.4, 3.6)) if not .5 < b / sec < .65]  # never on the still
    out, was = [], None
    for i in range(n):
        s = i / fps
        x, y, z, roll = camera(p.camera, i / max(1, n - 1), sec)
        j = int(s * 12)  # mouths change 12 times a second, like drawn animation, and close between syllables
        loud = env[min(n - 1, int(j / 12 * fps)):max(1, int((j + 1) / 12 * fps))].mean() if talks else 0
        was = was or (x, y, z)
        beat = math.exp(-((s * 1.25 % 1 - .1) / .07) ** 2) + .6 * math.exp(-((s * 1.25 % 1 - .34) / .07) ** 2) if p.sfx == "heartbeat" else 0
        out.append(dict(
            x=x, y=y, z=z, roll=math.radians(roll),
            blur=((x - was[0]) * .6, (y - was[1]) * .6, (z - was[2]) * .5),  # what a real shutter would smear
            breath=.0038 * math.sin(s * 2.3 + p.seed), talk=bool(loud > .3 and j % 4 != 3), blink=any(0 <= s - b < .12 for b in blinks),
            flash=hit and s < .06, hit=math.exp(-s * 7) if hit else 0.,
            lines=max(math.exp(-max(0, s - .25) * 5) if hit else 0., .55 if p.framing == "action" else 0.), tick=int(s * 12),
            pulse=.3 * beat + (.1 * (1 + math.sin(s * 2)) if p.mood == "menace" else 0),
            bub=(.82 + .18 * ease(s / .14), min(1., (s + 1 / fps) / .1)), word=(1 + .55 * math.exp(-max(0, s - .04) * 16), float(s >= .04)),
            fade=min(1., (s + 1 / fps) / .2) if fade == "in" else min(1., (sec - s) / .2) if fade == "out" else 1.))
        was = (x, y, z)
    return out


def source(P, f: dict, k: float, crop: float = 1.) -> np.ndarray:
    """Screen point (centre 0, in frame widths) -> the same point on the picture, for something at nearness k."""
    c, s = math.cos(f["roll"]), math.sin(f["roll"])
    q = (np.asarray(P, float) - np.float64([f["x"], f["y"]]) * k) / (crop * (1 + (f["z"] - 1) * k))
    return q @ np.array([[c, -s], [s, c]])


def least_zoom(tl: list[dict], half: tuple[float, float], h_w: float, ks: tuple[float, float]) -> float:
    """The one steady zoom that keeps the edge of the picture out of sight in every frame."""
    corners = np.array([[a / 2, b * h_w / 2] for a in (-1, 1) for b in (-1, 1)])
    return max(1., max(float(np.abs(source(corners, f, k) / half).max()) for f in tl for k in ks) * 1.002)


# ---- drawing with the graphics card ----
VERT = "#version 330\nin vec2 at; void main(){ gl_Position=vec4(at,0,1); }"
SCENE = """#version 330
uniform sampler2D pic, back, near;  // near: r back, g figure, b matte
uniform vec2 size, half_; uniform vec4 cam; uniform float crop, breath, k0, gap; out vec4 o;
vec2 src(vec2 P, float k){ float c=cos(cam.w), s=sin(cam.w); vec2 q=(P-cam.xy*k)/(crop*(1.+(cam.z-1.)*k)); return vec2(c*q.x+s*q.y, -s*q.x+c*q.y); }
vec2 uv(vec2 q){ return q/half_*.5+.5; }
void main(){
  vec2 P=(gl_FragCoord.xy/size-.5)*vec2(1., size.y/size.x), a=src(P,k0+.12), b=src(P,k0+gap);
  for(int i=0;i<4;i++) a=src(P, k0+.25*texture(near,uv(a)).r);          // the background recedes smoothly
  for(int i=0;i<3;i++) b=src(P, k0+gap+.14*(texture(near,uv(b)).g-.5));  // the figure has its own depth
  b.y=half_.y+(b.y-half_.y)/(1.+breath);
  float m=texture(near,uv(b)).b;
  o=vec4(mix(texture(back,uv(a)).rgb, texture(pic,uv(b)).rgb, m), m);
}"""
GLOW = """#version 330
uniform sampler2D tex; uniform vec2 step_; uniform int first; out vec4 o;
void main(){ vec2 u=gl_FragCoord.xy/vec2(textureSize(tex,0)); if(first==1) u=gl_FragCoord.xy*step_; vec3 c=vec3(0); float n=0.;
  for(int i=-6;i<=6;i++){ float g=exp(-float(i*i)/14.); vec2 d=first==1 ? step_*float(i)*.33 : step_*float(i); vec4 t=texture(tex,u+d);
    if(first==1){ float l=dot(t.rgb,vec3(.299,.587,.114)); t.rgb*=smoothstep(.72,1.,l)*(1.-.85*t.a); }  // lamps and windows glow, white faces do not
    c+=t.rgb*g; n+=g; }
  o=vec4(c/n,1); }"""
FINAL = """#version 330
uniform sampler2D scene, glow, bubble, word; uniform vec2 size, focus, bub_at, word_at, bub, wrd; uniform vec3 blur;
uniform float hit, flash, lines, dark, tick, pulse, fade; out vec4 o;
float rnd(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
vec4 letters(sampler2D t, vec2 u, vec2 at, vec2 sa){ vec2 v=at+(u-at)/sa.x; return any(greaterThan(abs(v-.5),vec2(.5))) ? vec4(0) : texture(t,v)*sa.y; }
void main(){
  vec2 u=gl_FragCoord.xy/size, asp=vec2(1.,size.y/size.x), d=(u-focus)*asp; vec3 c=vec3(0);
  vec2 v=blur.xy/asp+(u-.5)*blur.z, ca=(u-focus)*.011*hit; int n=length(v*size)>1.5 ? 12 : 1;
  for(int i=0;i<n;i++){ vec2 q=u+(n>1 ? v*(float(i)/float(n-1)-.5) : vec2(0));
    c+=hit>.02 ? vec3(texture(scene,q+ca).r, texture(scene,q).g, texture(scene,q-ca).b) : texture(scene,q).rgb; }
  c=c/float(n); c+=texture(glow,u).rgb*(.34+.25*hit)*(1.-c);
  if(lines>.01){ // ink strokes that run in from the edge, redrawn 12 times a second
    float a=atan(d.y,d.x)/6.2831853*150., id=floor(a), r=length(d), k=rnd(vec2(id,tick)), r0=.34+.3*rnd(vec2(id,tick+7.))+(1.-lines)*.25;
    float w=(r-r0)*(.5+1.6*rnd(vec2(id,tick+3.))), e=abs(fract(a)-.5), aa=150./6.2831853/(r*size.x);
    if(k>.52) c=mix(c, dark>.5 ? vec3(.93) : vec3(.03), smoothstep(aa,-aa,e-w)*min(1.,lines*1.5)*(dark>.5?.75:.9)); }
  if(flash>.5){ float l=dot(c,vec3(.299,.587,.114)); c=vec3(1.-smoothstep(.16,.42,l)); }  // one inverted ink frame on impact
  c*=1.-pulse*smoothstep(.3,.75,length((u-.5)*vec2(1.,.9)));
  vec4 t=letters(word,u,word_at,wrd); c=c*(1.-t.a)+t.rgb; t=letters(bubble,u,bub_at,bub); c=c*(1.-t.a)+t.rgb;
  o=vec4((c*fade).bgr,1);  // the order ffmpeg reads
}"""


class Shader:
    """One OpenGL 3.3 context per shot. Raises where there is none, and the caller draws with OpenCV instead."""

    def __init__(self, scene: dict, w: int, h: int):
        import moderngl
        self.w, self.h, self.s = w, h, scene
        with _open:  # Windows registers a hidden window here, one at a time
            try:
                self.gl = moderngl.create_context(standalone=True, require=330)
            except Exception:
                if not sys.platform.startswith("linux"):
                    raise
                self.gl = moderngl.create_context(standalone=True, require=330, backend="egl")
        g, self.name = self.gl, self.gl.info["GL_RENDERER"]
        try:
            self.quad = quad = g.buffer(np.float32([-1, -1, 3, -1, -1, 3]).tobytes())
            self.scene, self.glow, self.final = (g.vertex_array(g.program(VERT, f), [(quad, "2f", "at")]) for f in (SCENE, GLOW, FINAL))
            self.faces = {k: self._tex(im) for k, im in scene["pics"].items()}
            self.back, self.near = self._tex(scene["back"]), self._tex(np.dstack([scene["near"][0], scene["near"][1], scene["matte"]]), "RGB")
            self.empty = g.texture((1, 1), 4, bytes(4))
            self.bubble = self.word = self.empty
            self.a, self.b, self.c = (g.framebuffer([g.texture(z, 4)]) for z in ((w, h), (w // 4, h // 4), (w // 4, h // 4)))
            for x in (self.a, self.b, self.c):
                x.color_attachments[0].repeat_x = x.color_attachments[0].repeat_y = False
            self.out = g.framebuffer([g.renderbuffer((w, h), 4)])
        except Exception:
            g.release()
            raise

    def _tex(self, im: np.ndarray, swizzle: str = "BGR"):
        im = np.ascontiguousarray(im)
        t = self.gl.texture(im.shape[1::-1], im.shape[2], im.tobytes(), alignment=1)
        t.swizzle, t.repeat_x, t.repeat_y = swizzle + ("A" if im.shape[2] == 4 else "1"), False, False
        return t

    def letters(self, bub, word) -> None:
        self.bubble, self.word = (self.empty if x is None else self._tex(x) for x in (bub, word))

    def _draw(self, va, target, tex: dict, **u) -> None:
        target.use()
        for i, (k, t) in enumerate(tex.items()):
            t.use(i)
            va.program[k] = i
        for k, x in u.items():
            va.program[k] = x
        va.render()

    def draw(self, f: dict, letters: bool = True) -> None:
        s, size = self.s, (self.w, self.h)
        look = "talk" if f["talk"] and "talk" in self.faces else "blink" if f["blink"] and "blink" in self.faces else "pic"
        self._draw(self.scene, self.a, {"pic": self.faces[look], "back": self.back, "near": self.near}, size=size, half_=s["half"], cam=(f["x"], f["y"], f["z"], f["roll"]), crop=s["crop"], breath=f["breath"], k0=s["k0"], gap=s["gap"])
        small = (1 / (self.w // 4), 1 / (self.h // 4))
        self._draw(self.glow, self.b, {"tex": self.a.color_attachments[0]}, step_=small, first=1)
        for x, y in ((1.6, 0), (0, 1.6)):
            self._draw(self.glow, self.c, {"tex": self.b.color_attachments[0]}, step_=(small[0] * x, small[1] * y), first=0)
            self.b, self.c = self.c, self.b
        on = float(letters)
        self._draw(self.final, self.out, {"scene": self.a.color_attachments[0], "glow": self.b.color_attachments[0], "bubble": self.bubble, "word": self.word}, size=size, focus=s["focus"], bub_at=s["bub_at"], word_at=s["word_at"],
                   bub=(f["bub"][0], f["bub"][1] * on), wrd=(f["word"][0], f["word"][1] * on), blur=f["blur"], hit=f["hit"], flash=float(f["flash"]), lines=f["lines"], dark=float(s["dark"]), tick=float(f["tick"]), pulse=f["pulse"], fade=f["fade"])

    def frame(self, f: dict, letters: bool = True) -> np.ndarray:
        """Blue, green, red, unused."""
        self.draw(f, letters)
        return np.frombuffer(self.out.read(components=4, alignment=1), np.uint8).reshape(self.h, self.w, 4)

    def close(self) -> None:
        self.gl.release()


class Plain:
    """Without OpenGL 3.3: two flat layers and the same camera, mouth, breathing, lettering and impact frame."""
    name = "OpenCV"

    def __init__(self, scene: dict, w: int, h: int):
        self.s, self.w, self.h, self.bub, self.word = scene, w, h, None, None

    def letters(self, bub, word) -> None:
        self.bub, self.word = ((None if x is None else x.astype(np.float32)) for x in (bub, word))

    def _warp(self, im, f, k, breath=0.):
        """Three points are enough to describe the whole move."""
        s, (H, W) = self.s, im.shape[:2]
        scr = np.float32([[0, 0], [self.w, 0], [0, self.h]])
        q = source((scr / (self.w, self.h) - .5) * (1, self.h / self.w), f, k, s["crop"])
        q[:, 1] = s["half"][1] + (q[:, 1] - s["half"][1]) / (1 + breath)
        M = cv2.getAffineTransform(scr, np.float32((q / s["half"] * .5 + .5) * (W, H)))
        return cv2.warpAffine(im, M, (self.w, self.h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)

    def _over(self, im, layer, at, sa):
        if layer is None or not sa[1]:
            return im
        k, (x, y) = sa[0], (at[0] * self.w, at[1] * self.h)
        t = layer if k < 1.003 and k >= 1 else cv2.warpAffine(layer, np.float32([[k, 0, x * (1 - k)], [0, k, y * (1 - k)]]), (self.w, self.h))
        a, b, c, d = cv2.boundingRect((t[..., 3] > 0).astype(np.uint8))  # touch only the part that has letters
        t, z = t[b:b + d, a:a + c], im[b:b + d, a:a + c]
        im[b:b + d, a:a + c] = np.clip(z * (1 - t[..., 3:] * (sa[1] / 255)) + t[..., :3] * sa[1], 0, 255).astype(np.uint8)
        return im

    def frame(self, f: dict, letters: bool = True) -> np.ndarray:
        s = self.s
        im = self._warp(s["back"], f, s["k0"] + .12)
        if s["matte"].any():
            look = "talk" if f["talk"] and "talk" in s["pics"] else "blink" if f["blink"] and "blink" in s["pics"] else "pic"
            k = s["k0"] + s["gap"]
            a = self._warp(s["matte"], f, k, f["breath"]).astype(np.float32) / 255
            im = cv2.blendLinear(self._warp(s["pics"][look], f, k, f["breath"]), im, a, 1 - a)
        if (n := int(abs(f["blur"][0]) * self.w)) > 2:
            im = cv2.blur(im, (n | 1, 1))
        if f["flash"]:
            im = cv2.cvtColor(np.where(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) > 72, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        if letters:
            im = self._over(self._over(im, self.word, s["word_at"], f["word"]), self.bub, s["bub_at"], f["bub"])
        return cv2.cvtColor(im if f["fade"] >= 1 else cv2.convertScaleAbs(im, alpha=f["fade"]), cv2.COLOR_BGR2BGRA)

    def close(self) -> None:
        pass


SOFT = ("llvmpipe", "softpipe", "swiftshader", "gdi generic", "basic render", "swrast")


def renderer(scene: dict, w: int, h: int):
    """The shader on any real graphics card. On a processor pretending to be one, OpenCV is about twice as fast."""
    want = os.getenv("BEAR_DRAW", "")  # "opencv" or "shader" forces one
    if want != "opencv":
        try:
            r = Shader(scene, w, h)
            if want == "shader" or not any(x in r.name.lower() for x in SOFT):
                return r
            r.close()
        except Exception:  # no OpenGL 3.3 here: old driver, remote desktop, build server
            pass
    return Plain(scene, w, h)


# ---- encoding ----
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
NVENC = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "0", "-forced-idr", "1", "-no-scenecut", "1"]


def video_args(fps: int, codec: list[str]) -> list[str]:
    """Every clip is written the same way, so clips join by copying."""
    return [*codec, "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-profile:v", "high", "-g", str(fps), "-keyint_min", str(fps), "-bf", "0", "-fps_mode", "cfr", "-r", str(fps),
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-video_track_timescale", str(TICKS), "-movflags", "+faststart"]


@lru_cache(1)
def codec() -> tuple[str, ...]:
    """NVENC only after it has really encoded something: a listed encoder can still fail on the driver."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=.5", *video_args(30, NVENC), "-f", "null", "-"], capture_output=True)
    return tuple(X264 if r.returncode else NVENC)


def writer(out: list[str], w: int, h: int, fps: int, c) -> subprocess.Popen:
    return subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-an", *video_args(fps, list(c)), *out], stdin=subprocess.PIPE, stderr=subprocess.PIPE)


# ---- one shot ----
def build_scene(p: PanelBlueprint, art: dict, w: int, h: int, tl: list[dict]) -> dict:
    im = read_image(art["picture"])[..., :3]
    H, W = im.shape[:2]
    base = max(w / W, h / H)
    k0, gap = .32, GAP[p.framing]
    half = (.5 * W * base / w, .5 * H * base / w)
    crop = least_zoom(tl, half, h / w, (k0, k0 + gap + .07))
    lay = layers(art["picture"])
    size = (round(W * base * crop), round(H * base * crop))
    big = lambda x: cv2.resize(x, size, interpolation=cv2.INTER_CUBIC if size[0] > W else cv2.INTER_AREA)
    named = [(c.id, f) for c, f in zip(p.cast, art.get("faces") or []) if f]  # a face the painter could not find is None
    pics, faces = {"pic": im}, [f for _, f in named]
    who = next((i for i, (n, _) in enumerate(named) if n == p.speaker), -1)
    for k in ("talk", "blink"):
        if not art.get(k):
            continue
        x = read_image(art[k])[..., :3]
        x = x if x.shape == im.shape else cv2.resize(x, (W, H))
        if faces:  # change the faces only: the rest of a second painting never matches to the pixel
            m = np.zeros((H, W), np.float32)
            for a, b, c, d in ([faces[who]] if k == "talk" and 0 <= who < len(faces) else faces):
                cv2.ellipse(m, (int((a + c) / 2 * W), int((b + d) / 2 * H)), (max(1, int((c - a) * .75 * W)), max(1, int((d - b) * .75 * H))), 0, 0, 360, 1, -1)
            m = cv2.GaussianBlur(m, (0, 0), W / 200)[..., None]
            x = (x * m + im * (1 - m)).astype(np.uint8)
        pics[k] = x
    figure = lay["matte"].any()
    if not figure:  # nobody stands out: everything is one layer, so the mouth must move there
        lay["matte"], lay["near"][1] = np.full((H, W), 255, np.uint8), lay["near"][0]
        gap = .12
    return dict(pics={k: big(x) for k, x in pics.items()}, back=big(lay["back"]), matte=np.clip(big(lay["matte"]), 0, 255), near=lay["near"], half=half, crop=crop, k0=k0, gap=gap,
                figure=bool(figure), dark=im.mean() < 120, focus=(.5, .5), bub_at=(.5, .5), word_at=(.5, .5), who=who, faces=faces) | {"near": [big(x) for x in lay["near"]]}


def on_screen(face, s: dict, f: dict, h_w: float) -> list[float]:
    """Where a face of the picture is in this frame."""
    k, c, n = s["k0"] + s["gap"], math.cos(f["roll"]), math.sin(f["roll"])
    q = np.array([[(face[i] - .5) * 2 * s["half"][0], (face[j] - .5) * 2 * s["half"][1]] for i in (0, 2) for j in (1, 3)])
    P = (q @ np.array([[c, n], [-n, c]]) * s["crop"] * (1 + (f["z"] - 1) * k) + np.array([f["x"], f["y"]]) * k) / (1, h_w) + .5
    return [float(v) for v in (*P.min(0), *P.max(0))]


def _spot(taken: list, w: int, h: int, seed: int) -> tuple[float, float]:
    """The corner for the sound word that is furthest from faces and bubble."""
    spots = [(.24, .2), (.76, .2), (.24, .8), (.76, .8)]
    hides = lambda c: sum(max(0, min(c[0] + .22, x1) - max(c[0] - .22, x0)) * max(0, min(c[1] + .16, y1) - max(c[1] - .16, y0)) for x0, y0, x1, y1 in taken)
    return min(spots[seed % 4:] + spots[:seed % 4], key=hides)


def _ink(im) -> np.ndarray:
    """Pillow picture -> blue, green, red, alpha with colours already multiplied by alpha."""
    x = np.asarray(im.convert("RGBA"))[..., [2, 1, 0, 3]].copy()
    x[..., :3] = (x[..., :3].astype(np.uint16) * x[..., 3:] // 255).astype(np.uint8)
    return x


def animate(p: PanelBlueprint, art: dict, out: Path, w: int, h: int, fps: int, frames: int, voice: np.ndarray | None = None, rate: int = 24000, fade: str = "") -> dict:
    out = Path(out)
    tl = timeline(p, frames, fps, voice, rate, fade)
    s = build_scene(p, art, w, h, tl)
    at = max(0, min(frames - round(.25 * fps) - 1, int(frames * .6)))  # letters are in, impact is over, any fade is not begun
    calm = tl[at] | {"fade": 1., "hit": 0., "flash": False, "blur": (0, 0, 0), "bub": (1., 1.), "word": (1., 1.), "lines": tl[at]["lines"]}
    faces = [on_screen(f, s, tl[at], h / w) for f in s["faces"]]
    # The bubble stands still while faces drift, so it must stay off everywhere a face goes.
    ways = [np.array([on_screen(f, s, tl[i], h / w) for i in {0, at, frames - 1}]) for f in s["faces"]]
    ways = [[*map(float, x[:, :2].min(0)), *map(float, x[:, 2:].max(0))] for x in ways]
    if faces:
        f = faces[s["who"]] if 0 <= s["who"] < len(faces) else faces[0]
        s["focus"] = ((f[0] + f[2]) / 2, (f[1] + f[3]) / 2)
    r, tmp, luma, err = renderer(s, w, h), out.with_suffix(".tmp.mp4"), [], b""
    info: dict = {}
    try:
        clean = r.frame(calm, letters=False)[..., :3].copy()
        bub = word = None
        if p.line:
            im, info = bubble(p.line, w, h, clean, ways, s["who"], p.delivery, p.seed)
            bub, b = _ink(im), info["box"]
            s["bub_at"] = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if p.noise:
            s["word_at"] = _spot(ways + ([info["box"]] if info else []), w, h, p.seed)
            word = _ink(sound_word(p.noise, w, h, s["word_at"], p.seed))
        r.letters(bub, word)
        write_image(out.with_suffix(".jpg"), r.frame(calm)[..., :3])
        write_image(out.with_name(out.stem + "-clean.jpg"), clean)
        for c in dict.fromkeys((codec(), tuple(X264))):  # laptops allow only a few NVENC jobs at once
            ff, luma = writer([str(tmp)], w, h, fps, c), []
            try:
                for f in tl:
                    im = r.frame(f)
                    luma.append(float(im[::8, ::8, :3].mean()))
                    ff.stdin.write(im.tobytes())
            except (BrokenPipeError, OSError):
                pass
            finally:
                err = ff.communicate()[1]
            if ff.returncode == 0:
                break
        else:
            raise RuntimeError("ffmpeg could not write the panel: " + err.decode(errors="replace")[-400:])
    finally:
        r.close()
    tmp.replace(out)
    return {"video": str(out), "still": str(out.with_suffix(".jpg")), "clean": str(out.with_name(out.stem + "-clean.jpg")), "frames": frames, "luma": round(float(np.mean(luma)), 1),
            "bubble": info, "faces": faces, "figure": s["figure"], "drawn_by": r.name, "encoder": c[1]}


def speed(w: int = 1920, h: int = 1080, fps: int = 60) -> dict:
    """For `bear bench`: milliseconds per frame for drawing alone, for fetching the picture, and for encoding, each on its own."""
    p, n = PanelBlueprint(index=0, seconds=1, framing="action", camera="impact_shake", peak=True, sfx="impact"), max(30, fps)
    im = np.random.default_rng(1).integers(0, 255, (h // 8, w // 8, 3), np.uint8)
    im = cv2.resize(im, (w, h), interpolation=cv2.INTER_CUBIC)
    m = np.zeros((h, w), np.uint8)
    cv2.ellipse(m, (w // 2, h), (w // 5, h * 3 // 4), 0, 0, 360, 255, -1)
    tl = timeline(p, n, fps)
    s = dict(pics={"pic": im}, back=im[:, ::-1], matte=m, near=[im[..., 0], im[..., 1]], half=(.5, .5 * h / w), crop=1.1, k0=.32, gap=.4, dark=True, focus=(.5, .4), bub_at=(.5, .5), word_at=(.5, .5))
    r = renderer(s, w, h)
    try:
        r.letters(np.dstack([im, m]), None)
        shader, ms = isinstance(r, Shader), lambda t, k: round((time.perf_counter() - t) / k * 1000, 2)
        r.frame(tl[0])  # the first frame also compiles
        t = time.perf_counter()
        for f in tl:
            r.draw(f) if shader else r.frame(f)
            if shader:
                r.gl.finish()
        draw, t = ms(t, n), time.perf_counter()
        shots = [r.frame(f).tobytes() for f in tl[:10]]
        total, c = ms(t, 10), codec()
    finally:
        r.close()
    ff = writer(["-f", "null", "-"], w, h, fps, c)
    t = time.perf_counter()
    for i in range(n):
        ff.stdin.write(shots[i % 10])
    ff.communicate()
    return {"draw_ms": draw, "fetch_ms": round(max(0, total - draw), 2), "encode_ms": ms(t, n), "device": r.name, "encoder": c[1], "size": f"{w}x{h}", "fps": fps}
