"""bear: the command line."""
from __future__ import annotations
import argparse, contextlib, dataclasses, hashlib, json, shutil, sys, time
from pathlib import Path
import httpx, yaml
from . import MODELS, ROOT
from .hardware_profiler import probe


def fetch(url: str, to: Path) -> None:
    if to.is_file():
        return
    to.parent.mkdir(parents=True, exist_ok=True)
    tmp = to.with_suffix(to.suffix + ".part")
    h, have = hashlib.sha256(), tmp.stat().st_size if tmp.is_file() else 0  # a broken download carries on where it stopped
    with httpx.stream("GET", url, follow_redirects=True, timeout=60, headers={"Range": f"bytes={have}-"} if have else {}) as r:
        if r.status_code != 416:  # 416: every byte is already here
            r.raise_for_status()
            with open(tmp, "ab" if r.status_code == 206 else "wb") as f:
                for b in r.iter_bytes(1 << 20):
                    f.write(b)
    with open(tmp, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    known = json.loads((ROOT / "config/checksums.json").read_text())
    if known.get(to.relative_to(MODELS).as_posix()) != h.hexdigest():
        tmp.unlink()
        raise RuntimeError(f"{to.name} is not the file Bear was tested with; it was deleted")
    tmp.replace(to)
    print(f"  {to.name}  {to.stat().st_size / 2**20:.0f} MB")


def unpack(pack: Path, to: Path) -> None:
    """Unpacked beside its final place first, so a stopped install is never mistaken for a finished one."""
    if to.is_dir():
        return
    tmp = to.with_name(to.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.unpack_archive(pack, tmp, **({} if pack.name.endswith(".zip") else {"filter": "data"}))
    for exe in tmp.rglob("*-server"):  # zip files forget which file is a program
        exe.chmod(0o755)
    tmp.replace(to)


def setup(a) -> None:
    m, p = yaml.safe_load((ROOT / "config/models.yaml").read_text()), probe()
    hf = lambda r, f: f"https://huggingface.co/{r}/resolve/main/{f}"
    q = m[p.llm]
    fetch(hf(q["repo"], q["file"]), MODELS / q["file"])
    for f in m["kokoro"]["files"]:
        fetch(m["kokoro"]["url"] + f, MODELS / "kokoro" / f)
    tag = m["llama"]["tag"]
    name = m["llama"]["files"]["win" if sys.platform == "win32" else "mac" if sys.platform == "darwin" else "linux" if p.gpu_slots else "linux-cpu"]
    pack = MODELS / "packs" / name
    fetch(f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}/{name}", pack)
    unpack(pack, MODELS / "llama" / name)
    if a.clone:
        c = m["chatterbox"]
        for f in ["tokenizer.json"] + [f"onnx/{k}_{c['dtype']}.onnx{s}" for k in ("speech_encoder", "embed_tokens", "language_model", "conditional_decoder") for s in ("", "_data")]:
            fetch(hf(c["repo"], f), MODELS / "chatterbox" / f)
    if a.paint and sys.platform == "darwin":
        sys.exit("painted art is set up for Windows and Linux only")
    paint = a.paint or p.gpu_slots > 0 and not a.light and sys.platform != "darwin"
    if paint:
        c = m["painter"]
        for f in c["files"].values():
            fetch(hf(f["repo"], f["file"]), MODELS / "painter" / Path(f["file"]).name)
        name = c["engine"]["win" if sys.platform == "win32" else "linux"]
        pack = MODELS / "packs" / name
        fetch(f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{c['tag']}/{name}", pack)
        unpack(pack, MODELS / "painter/engine")
    if a.depth or paint:
        fetch(hf(m["depth"]["repo"], m["depth"]["file"]), MODELS / "depth" / Path(m["depth"]["file"]).name)


def make(a) -> int:
    from .swarm_runner import Swarm
    d, clone = Path(a.project), dict(x.split("=", 1) for x in a.voice or [])
    s = Swarm(d, probe(), tuple(map(int, a.size.split("x"))) if a.size else None, clone or None)
    if a.bible:
        s.lore.load_bible(ROOT / "config/series_bible.yaml" if a.bible == "default" else a.bible)
    if a.cmd == "resume":
        s.b.revive()
    else:
        s.plan(a.mode, a.story, a.seed, a.parts)
    t = time.time()
    ok = s.run()
    for x in s.b.dead():
        print("failed:", x["key"], (x["error"] or "").strip().splitlines()[-1:])
    if s.manifests():
        e = s.episode(s.lore.about()["title"])
        print(f"\n{e['file']}  {e['seconds']:.1f}s of video, made in {time.time() - t:.0f}s")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser("bear")
    sub = ap.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("studio", help="open the studio in your browser (default)")
    x.add_argument("--port", type=int, default=8787)
    x.add_argument("--no-browser", action="store_true")
    sub.add_parser("doctor", help="show what this computer can do")
    x = sub.add_parser("setup", help="download the free models once")
    x.add_argument("--clone", action="store_true")
    x.add_argument("--depth", action="store_true")
    x.add_argument("--paint", action="store_true", help="painted manhwa art, 5.4 GB; on by default with a graphics card")
    x.add_argument("--light", action="store_true", help="skip painted art, keep the simple 3D look")
    for n, h in (("make", "write, draw, voice and join new clips; run it again to continue the story"), ("resume", "carry on after a stop or a failure")):
        x = sub.add_parser(n, help=h)
        if n == "make":
            x.add_argument("story", nargs="?", default="", help="one sentence; leave it out to carry on from the last moment")
            x.add_argument("--mode", choices=("page", "clip", "chapter", "arc"), default="clip", help="one page, a one-minute clip, a full chapter, or a 30-minute arc")
            x.add_argument("--parts", type=int, default=0, help="how many parts to make, instead of the usual number for the mode")
        x.add_argument("--project", default="projects/default")
        x.add_argument("--bible", help="your own cast file, or: default. Without it Bear invents a cast from your sentence")
        x.add_argument("--size", help="for example 720x1280 for vertical")
        x.add_argument("--voice", action="append", metavar="ROLE=VOICE", help="use a saved clone, e.g. jin=me or *=me")
        x.add_argument("--seed", type=int, default=1)
    x = sub.add_parser("book", help="turn a series into a print PDF, an e-book and a reader that plays its videos")
    x.add_argument("--project", default="projects/default")
    x.add_argument("--bleed", action="store_true", help="add 0.125 inch around the PDF pages for a printer to cut off")
    x.add_argument("--no-video", action="store_true", help="leave the films out of the e-book, because some shops refuse them")
    x = sub.add_parser("bench", help="make one real clip and print the speed and memory this computer reached")
    x.add_argument("--project", default="projects/bench")
    x.add_argument("--mode", choices=("page", "clip", "chapter"), default="clip")
    sub.add_parser("mcp", help="let an AI assistant drive Bear (Model Context Protocol)")
    x = sub.add_parser("ideas", help="story ideas from what is new in the world (goes online)")
    x.add_argument("topic", nargs="?", default="", help="for example: deep sea, chess, old trains")
    x = sub.add_parser("clone", help="save a voice you have permission to use")
    x.add_argument("id")
    x.add_argument("wav")
    x.add_argument("--speaker", required=True, help="whose voice this is")
    x.add_argument("--i-have-permission", action="store_true", required=True, help="this is my voice, or this person agreed")
    x = sub.add_parser("say", help="Voice Lab: turn text into a sound file")
    x.add_argument("text")
    x.add_argument("--voice", default="narrator", help="a saved clone or a built-in voice")
    x.add_argument("--as", dest="role", help="make a clone sound like a role, e.g. gravelly_antagonist")
    x.add_argument("--feel", default="calm", help="angry, sad, happy, afraid, shocked, determined or smug")
    x.add_argument("--out", default="voice.wav")
    a = ap.parse_args(sys.argv[1:] or ["studio"])
    if a.cmd == "doctor":
        p = dataclasses.asdict(probe())
        print(json.dumps(p | {"ffmpeg": bool(shutil.which("ffmpeg")), "node": bool(shutil.which("node"))}, indent=1, default=str))
    elif a.cmd == "studio":
        import threading, uvicorn, webbrowser
        from .api import build
        url = f"http://127.0.0.1:{a.port}"
        if not a.no_browser:
            threading.Timer(1.5, webbrowser.open, (url,)).start()
        print("Bear is at", url, "(Ctrl+C to stop)")
        uvicorn.run(build(), host="127.0.0.1", port=a.port, log_level="warning")
    elif a.cmd == "bench":
        from .bench import bench
        print(json.dumps(bench(Path(a.project), a.mode), indent=1))
    elif a.cmd == "mcp":
        from .mcp_server import server
        server.run()
    elif a.cmd == "ideas":
        from .scout import ideas
        from .storyboard import Writer
        from .vram_mutex import VramMutex
        p = probe()
        try:
            with VramMutex(MODELS / "gpu.db").lease("bear", timeout=5) if p.gpu_slots else contextlib.nullcontext():  # never two models on one card
                for x in ideas(Writer(p.llm, p.ctx, p.gpu_slots > 0), a.topic):
                    print(f"\n{x['idea']}\n  from: {x['from']}")
        except (RuntimeError, TimeoutError, httpx.HTTPError) as e:
            sys.exit(f"no ideas: {e}")
        print('\nLike one?  bear make "paste it here" --project new-name')
    elif a.cmd == "setup":
        setup(a)
    elif a.cmd == "book":
        from .book import make as bind
        try:
            r = bind(Path(a.project), a.bleed, video=not a.no_video)
        except ValueError as e:
            sys.exit(f"no book: {e}")
        print(f"{r['folder']}: reader.html, book.epub, book.pdf  {r['pages']} pages\nprint sharpness: usually {r['dpi']} dpi, lowest {r['dpi_low']} (printers like 300)")
    elif a.cmd == "clone":
        from .voice_engine import Registry
        print("saved:", Registry().enroll(a.id, a.wav, a.speaker, "permission confirmed on the command line").id)
    elif a.cmd == "say":
        from .voice_engine import Registry, save, speak
        r = Registry()
        try:
            x, _ = speak(a.text, r.resolve(a.role, a.voice) if a.role else r.get(a.voice), 1, a.feel)
        except (ValueError, FileNotFoundError) as e:
            print(e, file=sys.stderr)
            return 1
        save(a.out, x)
        print(f"{a.out}  {len(x) / 24000:.1f}s")
    else:
        return make(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
