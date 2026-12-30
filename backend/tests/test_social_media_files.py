"""Phone uploads: parts that arrive late or twice, copies that every platform takes, and the photo border.
The video tests make their own short clips and need the converter (pip install imageio-ffmpeg).
Run: cd backend && python -m pytest tests/test_social_media_files.py"""
import io
import subprocess
import time

import pytest
from PIL import Image

import social_media_files as smf
from test_module_fixes import erp  # noqa: F401  (fixture: the app on a throwaway database)

EXE = smf.ffmpeg_path()
needs_ffmpeg = pytest.mark.skipif(not EXE, reason="no video converter here")


def _photo(w, h, kind="JPEG", colour=(200, 30, 30)):
    b = io.BytesIO()
    Image.new("RGB", (w, h), colour).save(b, kind)
    return b.getvalue()


def _clip(path, size, codec="libx264", seconds=3.2, extra=()):
    subprocess.run([EXE, "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=10", "-f", "lavfi", "-i",
                    "sine=frequency=440", "-t", str(seconds), "-c:v", codec, "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    *extra, str(path)], check=True, timeout=60)
    return str(path)


# ---------------- parts ----------------

def test_parts_can_come_in_any_order_and_twice(tmp_path):
    up = smf.Uploads(str(tmp_path))
    data = bytes(range(256)) * 20000                       # just over two parts
    m = up.start("p1", "u1", "a.mp4", "video/mp4", len(data))
    assert m["parts"] == 3
    cut = [data[i:i + smf.PART_SIZE] for i in range(0, len(data), smf.PART_SIZE)]
    up.put(m["id"], 2, cut[2])
    up.put(m["id"], 0, cut[0])
    with pytest.raises(smf.FileProblem):
        up.join(m["id"])                                    # one is still missing
    with pytest.raises(smf.FileProblem):
        up.put(m["id"], 1, cut[1][:-5])                     # cut off on the way
    assert up.put(m["id"], 1, cut[1]) == 3
    assert up.put(m["id"], 1, cut[1]) == 3
    assert open(up.join(m["id"]), "rb").read() == data


def test_old_and_strange_uploads(tmp_path):
    up = smf.Uploads(str(tmp_path))
    m = up.start("p1", "u1", "a.jpg", "image/jpeg", 10)
    for bad in ("../../etc", "", "0" * 32):
        with pytest.raises(KeyError):
            up.get(bad)
    up.sweep(time.time() + 60)
    assert up.get(m["id"])
    up.sweep(time.time() + smf.KEEP_SECONDS + 60)
    with pytest.raises(KeyError):
        up.get(m["id"])


def test_type_is_worked_out_from_the_name_when_the_phone_leaves_it_out():
    assert smf.guess_mime("VID_1.MOV", "") == "video/quicktime"
    assert smf.guess_mime("IMG_1.heic", "application/octet-stream") == "image/heic"
    assert smf.guess_mime("a.pdf", "application/pdf") == "application/pdf"


# ---------------- videos ----------------

PHONE = """  Duration: 00:00:42.50, start: 0.000000, bitrate: 48211 kb/s
  Stream #0:0[0x1](eng): Video: hevc (Main 10) (hvc1 / 0x31637668), yuv420p10le(tv, bt2020nc/bt2020/arib-std-b67), 3840x2160, 48011 kb/s, 29.98 fps, 30 tbr
      Side data:
        displaymatrix: rotation of -90.00 degrees
  Stream #0:1[0x2](eng): Audio: aac (LC) (mp4a / 0x6134706D), 44100 Hz, stereo, fltp, 192 kb/s"""


def test_reads_an_upright_phone_recording():
    i = smf.parse_probe(PHONE)
    assert (i["width"], i["height"], i["seconds"]) == (2160, 3840, 42.5)
    assert i["video"] == "hevc" and i["hdr"] and not i["eight_bit"]
    assert smf.plan_video(i, 250 * smf.MB, "video/quicktime", False) == "convert"


def test_a_finished_reel_is_left_alone():
    i = {"width": 1080, "height": 1920, "seconds": 25.6, "video": "h264", "audio": "aac", "fps": 30, "eight_bit": True, "hdr": False}
    assert smf.plan_video(i, int(8.7 * smf.MB), "video/mp4", True) == "keep"
    assert smf.plan_video(i, int(8.7 * smf.MB), "video/mp4", False) == "remux"
    assert smf.plan_video({**i, "video": "hevc"}, 8 * smf.MB, "video/mp4", True) == "convert"
    with pytest.raises(smf.FileProblem):
        smf.plan_video({**i, "seconds": 2}, smf.MB, "video/mp4", True)


@needs_ffmpeg
def test_big_recording_becomes_a_1080p_mp4(tmp_path):
    src = _clip(tmp_path / "phone.mov", "1440x2560")
    assert not smf.index_first(src)
    out, info, done = smf.prepare_video(src, "video/quicktime")
    assert done == "convert" and (info["width"], info["height"]) == (1080, 1920)
    assert info["video"] == "h264" and info["audio"] == "aac" and info["eight_bit"] and smf.index_first(out)


@needs_ffmpeg
def test_sideways_recording_stays_upright_and_small_video_is_not_blown_up(tmp_path):
    lying = _clip(tmp_path / "lying.mp4", "640x360")
    turned = str(tmp_path / "turned.mov")
    subprocess.run([EXE, "-loglevel", "error", "-y", "-display_rotation", "90", "-i", lying, "-c", "copy", turned], check=True)
    assert smf.read_video(turned)["height"] == 640
    big = _clip(tmp_path / "hevc.mov", "640x360", "libx265", extra=("-x265-params", "log-level=error"))
    out, info, done = smf.prepare_video(big, "video/quicktime")
    assert done == "convert" and (info["width"], info["height"]) == (640, 360)


@needs_ffmpeg
def test_only_the_index_moves_when_that_is_all_that_is_wrong(tmp_path):
    src = _clip(tmp_path / "ok.mp4", "720x1280")
    out, info, done = smf.prepare_video(src, "video/mp4")
    assert done == "remux" and smf.index_first(out)


@needs_ffmpeg
def test_something_that_is_not_a_video(tmp_path):
    p = tmp_path / "x.mp4"
    p.write_bytes(b"not a video" * 100)
    with pytest.raises(smf.FileProblem):
        smf.prepare_video(str(p), "video/mp4")


# ---------------- photos ----------------

def test_tall_and_wide_photos_get_a_border_and_lose_nothing():
    for w, h in ((900, 1600), (3000, 1000), (1200, 1600)):
        assert not smf.fits_instagram(w, h)
        img = Image.open(io.BytesIO(smf.fit_for_instagram(_photo(w, h))))
        assert smf.fits_instagram(*img.size) and img.size[0] >= w and img.size[1] >= h
        assert img.getpixel((2, 2)) == (255, 255, 255)
        assert img.getpixel((img.size[0] // 2, img.size[1] // 2))[0] > 180
    ok = _photo(1080, 1350)
    assert smf.fit_for_instagram(ok) == ok


@pytest.mark.skipif(not smf.HEIC, reason="pillow-heif isn't installed")
def test_heic_photo_opens():
    assert smf.open_image(_photo(64, 48, "HEIF")).size == (64, 48)


# ---------------- through the API ----------------

class _Shelf:
    """Stands in for the database's file store."""
    def __init__(self): self.files = {}

    async def upload_from_stream(self, name, source, metadata=None):
        from bson import ObjectId
        i = ObjectId()
        self.files[i] = source.read()
        return i

    async def open_download_stream(self, i):
        b = io.BytesIO(self.files[i])

        class Out:
            length = len(self.files[i])
            async def read(self, n=-1): return b.read(n)
            def seek(self, n): b.seek(n)
        return Out()

    async def delete(self, i): self.files.pop(i)


@pytest.fixture()
def phone(erp, tmp_path, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient
    monkeypatch.setattr(erp, "_social_fs", _Shelf())
    monkeypatch.setattr(erp, "_social_uploads", smf.Uploads(str(tmp_path / "up")))
    with_loop = TestClient(erp.app)
    import anyio.from_thread
    with anyio.from_thread.start_blocking_portal() as portal:   # one loop, so work started by a request can finish
        with_loop.portal = portal
        yield with_loop


def _send(c, pid, name, mime, data, skip=()):
    r = c.post(f"/api/marketing/posts/{pid}/uploads", json={"name": name, "mime": mime, "size": len(data)})
    assert r.status_code == 200, r.text
    up = r.json()
    for i in range(up["parts"]):
        if i not in skip:
            assert c.put(f"/api/marketing/uploads/{up['id']}/{i}", content=data[i * up["part_size"]:(i + 1) * up["part_size"]]).status_code == 200
    return up["id"]


def _finish(c, uid):
    r = c.post(f"/api/marketing/uploads/{uid}/finish").json()
    for _ in range(300):
        if r["state"] != "preparing":
            return r
        time.sleep(0.1)
        r = c.get(f"/api/marketing/uploads/{uid}").json()
    raise AssertionError("still preparing")


def test_photo_goes_from_phone_to_post_and_to_instagram_with_a_border(phone, erp):  # noqa: F811
    pid = phone.post("/api/marketing/posts", json={}).json()["id"]
    r = _finish(phone, _send(phone, pid, "IMG 1.jpg", "image/jpeg", _photo(900, 1600)))
    assert r["state"] == "done", r
    m = r["post"]["media"][0]
    assert r["post"]["kind"] == "image" and (m["width"], m["height"]) == (900, 1600) and "token" not in m
    path = "/api/public" + m["url"].split("/api/public", 1)[1]
    assert Image.open(io.BytesIO(phone.get(path).content)).size == (900, 1600)
    assert smf.fits_instagram(*Image.open(io.BytesIO(phone.get(path + "?fit=instagram").content)).size)


@needs_ffmpeg
def test_recording_with_a_part_lost_on_the_way(phone, tmp_path):
    data = open(_clip(tmp_path / "v.mov", "1440x2560", extra=("-b:v", "12M", "-crf", "1")), "rb").read()
    assert len(data) > smf.PART_SIZE
    pid = phone.post("/api/marketing/posts", json={"title": "Reel"}).json()["id"]
    uid = _send(phone, pid, "VID_1.MOV", "", data, skip=(1,))
    r = _finish(phone, uid)
    assert r["state"] == "receiving" and r["missing"] == [1]
    phone.put(f"/api/marketing/uploads/{uid}/1", content=data[smf.PART_SIZE:2 * smf.PART_SIZE])
    r = _finish(phone, uid)
    assert r["state"] == "done", r
    m = r["post"]["media"][0]
    assert m["mime"] == "video/mp4" and m["name"] == "VID_1.mp4" and m["width"] == 1080 and r["post"]["kind"] == "video"
    again = phone.post(f"/api/marketing/posts/{pid}/uploads", json={"name": "b.mp4", "mime": "video/mp4", "size": 5})
    assert again.status_code == 400 and "already has a video" in again.text


def test_wrong_files_are_refused_before_they_are_sent(phone, erp):  # noqa: F811
    pid = phone.post("/api/marketing/posts", json={}).json()["id"]
    start = lambda **b: phone.post(f"/api/marketing/posts/{pid}/uploads", json=b)  # noqa: E731
    assert start(name="a.pdf", mime="application/pdf", size=10).status_code == 400
    assert "MB" in start(name="a.mp4", mime="video/mp4", size=5000 * smf.MB).json()["detail"]
    uid = start(name="a.jpg", mime="image/jpeg", size=10).json()["id"]
    erp.app.dependency_overrides[erp.get_current_user] = lambda: {"id": "u2", "name": "Other", "role": "marketing"}
    try:
        assert phone.get(f"/api/marketing/uploads/{uid}").status_code == 404
    finally:
        erp.app.dependency_overrides[erp.get_current_user] = lambda: {"id": "u1", "email": "t@example.com", "name": "Tester", "role": "admin"}


def test_a_broken_photo_says_so(phone):
    pid = phone.post("/api/marketing/posts", json={}).json()["id"]
    r = _finish(phone, _send(phone, pid, "a.jpg", "image/jpeg", b"nope" * 50))
    assert r["state"] == "failed" and "couldn't be read" in r["error"]


def test_a_photo_can_be_approved_though_youtube_is_ticked_by_default(phone, erp, monkeypatch):  # noqa: F811
    async def ready(platform, st=None): return {"ok": True, "route": "meta", "why": ""}
    monkeypatch.setattr(erp, "_social_connection", ready)
    p = phone.post("/api/marketing/posts", json={"title": "Fixture"}).json()
    assert p["targets"]["youtube"]["enabled"]
    # the text can be written while the photo is still on its way
    assert "#Shorts" in phone.post(f"/api/marketing/posts/{p['id']}/captions/generate?kind=video").json()["captions"]["youtube_title"]
    assert _finish(phone, _send(phone, p["id"], "a.jpg", "image/jpeg", _photo(1080, 1080)))["state"] == "done"
    phone.post(f"/api/marketing/posts/{p['id']}/captions/generate?kind=video")
    r = phone.post(f"/api/marketing/posts/{p['id']}/approve", json={"when": "slots"})      # far ahead, so nothing goes out
    assert r.status_code == 200, r.text
    r = r.json()
    assert r["kind"] == "image" and not r["targets"]["youtube"]["enabled"]
    assert r["status"] == "scheduled" and r["targets"]["instagram"]["status"] == "scheduled"
