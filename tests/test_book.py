import json, re, subprocess, zipfile
from xml.etree import ElementTree as ET
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from swarm import book
from swarm.blackboard import Blackboard
from swarm.chapter_stitcher import probe
from swarm.schemas import PanelBlueprint, SegmentManifest

EVIL = '</script><img src=x onerror=alert(1)> & "T" %BOOK%'


def project(root, w=640, h=360, n=7, clips=1, stills=True, board=True, peak=-1):
    """A series without models: coloured pictures, and the boxes the animator would have measured."""
    for c in range(1, clips + 1):
        d = root / f"clips/s{c:04d}"
        (d / "panels").mkdir(parents=True)
        ps = [PanelBlueprint(index=i, seconds=1, framing=["wide", "close", "medium"][i % 3], cast=[{"id": "min"}], speaker="min", line="" if i % 3 == 0 else f"<b>{i}</b> & go", sfx="impact" if i == 3 else "none", peak=i == peak) for i in range(n)]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}:r=12:d={n}", "-pix_fmt", "yuv420p", str(d / "clip.mp4")], check=True)
        for i in range(n if stills else 0):
            Image.new("RGB", (w, h), (30 * i, 90, 200)).save(d / f"panels/{i:03d}.jpg")
        (d / "manifest.json").write_text(SegmentManifest(segment=c, title=EVIL, video="", audio="", frames=12 * n, fps=12, width=w, height=h, panels=ps).model_dump_json())
        if board:
            b = Blackboard(root / "board.db")
            for p in ps:
                r = {"frames": 12, "faces": [[.55, .3, .7, .6]], "bubble": {"box": [.2, .05, .45, .3]} if p.line else {}}
                b.con.execute("INSERT INTO tasks(key,kind,segment,payload,status,priority,scented,born,gpu,max_attempts,result) VALUES(?,?,?,?,?,0,0,0,0,3,?)", (f"s{c:04d}/p{p.index:03d}/move", "move", c, "{}", "done", json.dumps(r)))
    (root / "series.json").write_text(json.dumps({"title": EVIL}))
    return root


@pytest.mark.parametrize("w,h", [(640, 360), (360, 640)])
def test_every_panel_once_in_order_and_inside_the_page(tmp_path, w, h):
    for n in (1, 2, 5, 12, 30):
        ch = book.load(project(tmp_path / str(n), w, h, n))[1][0]
        done = book.pages(ch["pics"])
        assert [c[0].p.index for page in done for c in page] == list(range(n)) and max(map(len, done)) <= 5
        art = book.Artist()
        for page in done:
            for q, x, y, cw, ch_ in page if len(page) > 1 else []:
                assert -1 <= x and x + cw <= book.FW + 1 and -1 <= y and y + ch_ <= book.FH - book.BLEED - 90
                assert art.cut(q, cw, ch_) is not None, "a face or bubble was cut off"


def test_units_say_which_parts_make_a_chapter(tmp_path):
    u = lambda *a: [dict(zip(("mode", "first", "last"), x)) for x in a]
    assert book.groups([], [1, 2, 3]) == [[1], [2], [3]]
    assert book.groups(u(("chapter", 1, 6), ("page", 7, 7), ("page", 8, 8), ("clip", 9, 9), ("arc", 10, 22)), list(range(1, 25))) == [[1, 2, 3, 4, 5, 6], [7, 8], [9], [*range(10, 16)], [*range(16, 22)], [22], [23], [24]]
    assert book.groups(u(("page", 1, 1), ("chapter", 2, 7), ("page", 8, 8)), [1, 2, 3, 8]) == [[1], [2, 3], [8]]
    p = project(tmp_path / "x", n=4, clips=3, board=False)
    (p / "project.json").write_text(json.dumps({"units": u(("chapter", 1, 2), ("page", 3, 3))}))
    book.make(p)
    data = json.loads(re.search(r"const B=(\{.*?\}),\$=", (p / "book/reader.html").read_text(encoding="utf8"))[1])
    films = [probe(p / "book" / c["video"]) for c in data["chapters"]]
    assert len(films) == 2 and films[0]["frames"] == 96 and films[1]["frames"] == 48


@pytest.mark.parametrize("w,h", [(640, 360), (360, 640)])
def test_a_long_chapter_is_30_to_60_pages(tmp_path, w, h):
    p = project(tmp_path, w, h, 22, clips=6, peak=17)  # one turning point in every part, as the writer makes them
    (p / "project.json").write_text(json.dumps({"units": [{"mode": "chapter", "first": 1, "last": 6}]}))
    ch = book.load(p)[1]
    n = len(book.pages(ch[0]["pics"])) + 1
    print(f"{len(ch[0]['pics'])} panels of {w}x{h}: {n} pages")
    assert len(ch) == 1 and len(ch[0]["pics"]) == 132 and 30 <= n <= 60


def test_the_epub_plays_each_chapter_unless_told_not_to(tmp_path):
    p, x = project(tmp_path / "x", clips=2), "{http://www.w3.org/1999/xhtml}"
    for on in (True, False):
        book.make(p, video=on)
        with zipfile.ZipFile(p / "book/book.epub") as z:
            films = [v for n in z.namelist() if n.endswith("xhtml") for v in ET.fromstring(z.read(n)).iter(x + "video")]
            assert len(films) == 2 * on and sum(n.endswith(".mp4") for n in z.namelist()) == 2 * on
            for v in films:
                assert v.get("poster") and "OEBPS/" + v.get("poster") in z.namelist() and "OEBPS/" + v.find(x + "source").get("src") in z.namelist() and v.find(x + "p").text
        assert (p / "book/video/s0002.mp4").is_file()


def test_peak_gets_its_own_page(tmp_path):
    pics = book.load(project(tmp_path))[1][0]["pics"]
    assert [q.loud for q in pics].index(True) == 3 and [p for p in book.pages(pics) if p[0][0].loud][0][0][3:] == (book.FW, book.FH)
    assert book.picture(PanelBlueprint(index=0, seconds=1, framing="wide", peak=True), pics[0].file, None, {}).loud


def test_files_are_sound_and_text_is_escaped(tmp_path):
    p = project(tmp_path / "x", clips=3)
    r = book.make(p, bleed=True)
    d = p / "book"
    pdf = (d / "book.pdf").read_bytes()
    assert len(re.findall(rb"/MediaBox \[0 0 441 666\]", pdf)) == r["pages"] and b"/TrimBox [0 9 432 657]" in pdf and b"/TrimBox [9 9 441 657]" in pdf
    for i, at in enumerate(re.findall(rb"(\d{10}) 00000 n", pdf)):
        assert pdf[int(at):].startswith(b"%d 0 obj" % (i + 1))
    z = zipfile.ZipFile(d / "book.epub")
    first = z.infolist()[0]
    assert first.filename == "mimetype" and first.compress_type == 0 and z.read("mimetype") == b"application/epub+zip"
    names, ns = set(z.namelist()), {"o": "http://www.idpf.org/2007/opf"}
    docs = {n: ET.fromstring(z.read(n)) for n in names if n.endswith(("xhtml", "opf", "xml"))}
    opf = docs["OEBPS/book.opf"]
    items = {i.get("id"): "OEBPS/" + i.get("href") for i in opf.findall(".//o:item", ns)}
    assert set(items.values()) | {"mimetype", "META-INF/container.xml", "OEBPS/book.opf"} == names and len(opf.findall(".//o:itemref", ns)) == r["pages"]
    assert opf.find(".//{http://purl.org/dc/elements/1.1/}title").text == EVIL
    pages = [docs[n] for n in names if re.search(r"p\d+\.xhtml", n)]
    assert all(e.get("alt") for x in pages for e in x.iter("{http://www.w3.org/1999/xhtml}img")) and "<b>1</b> & go" in "".join(e.get("alt") for x in pages for e in x.iter("{http://www.w3.org/1999/xhtml}img"))
    z.close()
    page = (d / "reader.html").read_text(encoding="utf8")
    assert "<img src=x" not in page and page.count("</script>") == 1 and "http" not in page
    data = json.loads(re.search(r"const B=(\{.*?\}),\$=", page)[1])
    assert data["title"] == EVIL and all((d / x["src"]).is_file() for x in data["pages"]) and all((d / x["src"]).is_file() for c in data["chapters"] for x in c["strip"]) and all((d / c["video"]).is_file() for c in data["chapters"])
    assert book.make(p)["pages"] == r["pages"] and b"/MediaBox [0 0 432 648]" in (d / "book.pdf").read_bytes()
    assert not (p / "book.part").exists() and not (p / "book.old").exists()


def test_old_clips_get_their_pictures_from_the_video(tmp_path):
    p = project(tmp_path / "a", stills=False)
    assert len(book.load(p)[1][0]["pics"]) == 7 and Image.open(p / "clips/s0001/panels/006.jpg").size == (640, 360)
    with pytest.raises(ValueError):
        book.load(project(tmp_path / "b", stills=False, board=False))


def test_studio_routes(tmp_path):
    import swarm.api as api
    project(tmp_path / "p/x")
    (tmp_path / "p/x/book.pdf").write_text("outside")
    c, h = TestClient(api.build(tmp_path / "p", tmp_path / "v"), base_url="http://127.0.0.1"), {"x-bear": "1"}
    assert c.post("/api/x/book").status_code == 403 and c.post("/api/none/book", headers=h).status_code == 400
    assert c.get("/api/status?name=x").json()["book"] == 0 and c.get("/book/x/reader.html").status_code == 404
    assert c.post("/api/x/book", headers=h).json()["pages"] > 3 and c.get("/api/status?name=x").json()["book"] > 0
    for f in ("reader.html", "book.pdf", "book.epub", "pages/001.jpg"):
        assert c.get("/book/x/" + f).status_code == 200
    assert c.get("/book/x/video/s0001.mp4", headers={"range": "bytes=0-9"}).status_code == 206
    for f in ("..%2Fboard.db", "%2E%2E/book.pdf", "pages/..%2F..%2Fboard.db", "pages", "%2Fetc%2Fpasswd", "video/s0001.mp4%0A"):
        assert c.get("/book/x/" + f).status_code == 404
    assert c.get("/book/..%2Fx/reader.html").status_code in (400, 404)
