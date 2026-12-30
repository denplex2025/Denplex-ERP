"""Phone uploads for social posts: files that arrive in parts, and copies every platform accepts.

A finished reel is a few MB, but a recording straight from a phone is not: a minute of 4K is over
300 MB, usually HEVC, with the index at the end of the file. Instagram asks for at most 1920 pixels
across, 25 Mbit/s and the index at the front, and YouTube through Windsor takes at most 100 MB. So:

* the phone sends the file in small parts and each part can be sent again, so a weak connection
  costs a few seconds and not the whole upload (Uploads);
* a video that isn't already right is made into a 1080p H.264 MP4 (prepare_video);
* photos open whatever the phone saved them as, HEIC included (open_image), and a photo that is too
  tall or too wide for Instagram gets a white border instead of being refused (fit_for_instagram).

No database and no network here: server.py owns both. Parts wait in a temporary folder on the
server's own disk, so a restart loses an unfinished upload and the phone starts it again.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageOps

try:  # HEIC photos (iPhone, and Samsung's "high efficiency" setting)
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIC = True
except Exception:  # the server still runs without it; a HEIC photo is then refused with a clear message
    HEIC = False

MB = 1024 * 1024
PART_SIZE = 2 * MB
KEEP_SECONDS = 6 * 3600          # an unfinished upload is thrown away after this
VIDEO_TYPES = {"video/mp4", "video/quicktime", "video/3gpp", "video/webm", "video/x-matroska"}
TARGET_MB = 90                   # the made copy stays under YouTube's 100 MB through Windsor
MAX_RATE = 10_000_000            # bits a second for the picture of a made copy
OK_RATE = 16_000_000             # a 1080p file up to this is sent on as it is
_BY_EXT = {"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime", "3gp": "video/3gpp", "webm": "video/webm",
           "mkv": "video/x-matroska", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
           "heic": "image/heic", "heif": "image/heif", "webp": "image/webp"}


class FileProblem(Exception):
    """The file can't be used. The message is written for the person who sent it."""


def ffmpeg_path() -> str:
    """The video converter: the one that comes with imageio-ffmpeg, or the system's. '' if neither."""
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.exists(p):
            return p
    except Exception:
        pass
    return shutil.which("ffmpeg") or ""


def guess_mime(name: str, mime: str) -> str:
    """Phones and file managers often leave the type blank, so the name's ending decides then."""
    mime = (mime or "").lower().split(";")[0].strip()
    if mime.startswith(("video/", "image/")):
        return mime
    return _BY_EXT.get((name or "").rsplit(".", 1)[-1].lower(), mime)


# ------------------------------------------------------------------------------------------------
# A file that arrives in parts
# ------------------------------------------------------------------------------------------------

class Uploads:
    """Each upload is a folder: meta.json and one file per part. Sending a part twice is harmless."""

    def __init__(self, root: str = ""):
        self.root = root or os.path.join(tempfile.gettempdir(), "erp-social-uploads")

    def _dir(self, uid: str) -> str:
        if not re.fullmatch(r"[a-f0-9]{32}", uid or ""):
            raise KeyError(uid)
        return os.path.join(self.root, uid)

    def start(self, post_id: str, owner: str, name: str, mime: str, size: int) -> Dict[str, Any]:
        self.sweep()
        uid = secrets.token_hex(16)
        os.makedirs(self._dir(uid))
        meta = {"id": uid, "post_id": post_id, "owner": owner, "name": name, "mime": mime, "size": int(size),
                "part_size": PART_SIZE, "parts": max(1, -(-int(size) // PART_SIZE)), "state": "receiving", "error": ""}
        self._save(meta)
        return meta

    def _save(self, meta: Dict[str, Any]):
        path = os.path.join(self._dir(meta["id"]), "meta.json")
        with open(path + ".new", "w") as f:
            json.dump(meta, f)
        os.replace(path + ".new", path)

    def get(self, uid: str) -> Dict[str, Any]:
        """KeyError when there is no such upload (or the server restarted since)."""
        try:
            with open(os.path.join(self._dir(uid), "meta.json")) as f:
                return json.load(f)
        except (FileNotFoundError, ValueError):
            raise KeyError(uid)

    def update(self, uid: str, **changes) -> Dict[str, Any]:
        meta = {**self.get(uid), **changes}
        self._save(meta)
        return meta

    def _part(self, uid: str, i: int) -> str:
        return os.path.join(self._dir(uid), f"{i:05d}.part")

    def put(self, uid: str, i: int, data: bytes) -> int:
        meta = self.get(uid)
        if meta["state"] != "receiving":
            return meta["parts"]
        if not 0 <= i < meta["parts"]:
            raise FileProblem("That part doesn't belong to this file.")
        want = meta["size"] - i * meta["part_size"] if i == meta["parts"] - 1 else meta["part_size"]
        if len(data) != want:
            raise FileProblem("A part of the file arrived incomplete.")
        tmp = f"{self._part(uid, i)}.{secrets.token_hex(4)}"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, self._part(uid, i))
        return len(self.have(uid))

    def have(self, uid: str) -> List[int]:
        return sorted(int(n[:5]) for n in os.listdir(self._dir(uid)) if n.endswith(".part"))

    def join(self, uid: str) -> str:
        """The whole file on disk. The parts are removed as they are used, so it never takes twice the room."""
        meta = self.get(uid)
        if self.have(uid) != list(range(meta["parts"])):
            raise FileProblem("Some parts of the file haven't arrived yet.")
        path = os.path.join(self._dir(uid), "whole")
        with open(path, "wb") as out:
            for i in range(meta["parts"]):
                with open(self._part(uid, i), "rb") as f:
                    shutil.copyfileobj(f, out, MB)
                os.remove(self._part(uid, i))
        return path

    def drop(self, uid: str):
        try:
            shutil.rmtree(self._dir(uid), ignore_errors=True)
        except KeyError:
            pass

    def drop_files(self, uid: str):
        """Free the disk but keep meta.json, so the phone can still ask how it ended."""
        for n in os.listdir(self._dir(uid)):
            if n != "meta.json":
                os.remove(os.path.join(self._dir(uid), n))

    def sweep(self, now: Optional[float] = None):
        now = now or time.time()
        if not os.path.isdir(self.root):
            return
        for n in os.listdir(self.root):
            p = os.path.join(self.root, n)
            try:
                newest = max([os.path.getmtime(p)] + [os.path.getmtime(os.path.join(p, f)) for f in os.listdir(p)])
                if now - newest > KEEP_SECONDS:
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass


# ------------------------------------------------------------------------------------------------
# Videos
# ------------------------------------------------------------------------------------------------

def read_video(path: str, exe: str = "") -> Dict[str, Any]:
    """Size as it is seen (phones store upright video sideways plus a turn), length and formats."""
    exe = exe or ffmpeg_path()
    r = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True, text=True, errors="replace", timeout=60)
    return parse_probe(r.stderr)


def parse_probe(text: str) -> Dict[str, Any]:
    v = next((ln for ln in text.splitlines() if re.search(r"Stream #.*Video:", ln) and "attached pic" not in ln), "")
    a = next((ln for ln in text.splitlines() if re.search(r"Stream #.*Audio:", ln)), "")
    dim = re.search(r"\b(\d{2,5})x(\d{2,5})\b", v)
    if not dim:
        raise FileProblem("That video couldn't be read. Save it as MP4 and try again.")
    w, h = int(dim.group(1)), int(dim.group(2))
    turn = re.search(r"rotation of (-?[\d.]+) degrees", text)
    if turn and round(abs(float(turn.group(1)))) % 180 == 90:
        w, h = h, w
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", text)
    seconds = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else 0.0
    fps = re.search(r"([\d.]+) fps", v)
    return {"width": w, "height": h, "seconds": seconds, "video": (re.search(r"Video: (\w+)", v) or [0, ""])[1],
            "audio": (re.search(r"Audio: (\w+)", a) or [0, ""])[1], "fps": float(fps.group(1)) if fps else 0.0,
            "eight_bit": bool(re.search(r"\byuvj?420p\b(?!\d)", v)), "hdr": bool(re.search(r"arib-std-b67|smpte2084", v)),
            "turned": bool(turn and float(turn.group(1)))}


def index_first(path: str) -> bool:
    """Whether an MP4 or MOV has its index (moov) before the picture data, as Instagram asks."""
    with open(path, "rb") as f:
        end = f.seek(0, 2)
        pos = 0
        while pos + 8 <= end:
            f.seek(pos)
            head = f.read(16)
            size, kind = int.from_bytes(head[:4], "big"), head[4:8]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if size == 1:
                size = int.from_bytes(head[8:16], "big")
            if size < 8:
                return False
            pos += size
    return False


def plan_video(info: Dict[str, Any], size: int, mime: str, moov_first: bool) -> str:
    """'keep' sends it as it is, 'remux' only moves the index (no quality lost), 'convert' makes a copy."""
    if info["seconds"] and info["seconds"] < 3:
        raise FileProblem("The video is shorter than 3 seconds, which Instagram doesn't take.")
    short, long_ = sorted((info["width"], info["height"]))
    rate = size * 8 / info["seconds"] if info["seconds"] else 0
    fine = (info["video"] == "h264" and info["eight_bit"] and not info["hdr"] and info["audio"] in ("", "aac")
            and short <= 1080 and long_ <= 1920 and info["fps"] <= 60 and rate <= OK_RATE and size <= TARGET_MB * MB)
    if not fine:
        return "convert"
    return "keep" if moov_first and mime == "video/mp4" else "remux"


def prepare_video(path: str, mime: str, exe: str = "") -> Tuple[str, Dict[str, Any], str]:
    """(file to use, what it is, what was done). Runs the converter, so call it off the event loop."""
    exe = exe or ffmpeg_path()
    if not exe:
        raise FileProblem("The server has no video converter. Send an MP4 under 100 MB.")
    info = read_video(path, exe)
    todo = plan_video(info, os.path.getsize(path), mime, index_first(path))
    if todo == "keep":
        return path, info, todo
    out = path + ".mp4"
    base = [exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", path, "-map", "0:v:0", "-map", "0:a:0?",
            "-map_metadata", "-1", "-movflags", "+faststart"]
    if todo == "remux":
        cmd = base + ["-c", "copy", out]
    else:
        # Fit inside 1080x1920 (or 1920x1080 lying down), never larger than it was, even sides.
        box = (1080, 1920) if info["height"] >= info["width"] else (1920, 1080)
        steps = [f"scale=w='min({box[0]},iw)':h='min({box[1]},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"]
        if info["hdr"]:   # phone HDR looks grey and washed out unless it is brought down to normal range
            steps += ["zscale=t=linear:npl=203", "format=gbrpf32le", "zscale=p=bt709", "tonemap=hable:desat=0",
                      "zscale=t=bt709:m=bt709:r=tv"]
        steps.append("format=yuv420p")
        rate = MAX_RATE
        if info["seconds"]:
            rate = min(rate, int(TARGET_MB * MB * 8 / info["seconds"]) - 128_000)
        if rate < 1_200_000:
            raise FileProblem("The video is too long to post in good quality. Cut it to under 9 minutes.")
        cmd = base + ["-vf", ",".join(steps), "-fpsmax", "60", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                      "-maxrate", str(rate), "-bufsize", str(rate * 2), "-threads", "4",
                      "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", out]
    if shutil.which("nice"):   # people using the ERP come first
        cmd = ["nice", "-n", "10"] + cmd
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=1800)
    except subprocess.TimeoutExpired:
        raise FileProblem("The video took too long to prepare. Send a shorter one.")
    if r.returncode or not os.path.exists(out) or os.path.getsize(out) < 1000:
        raise FileProblem("That video couldn't be converted. Save it as MP4 and try again.")
    if todo == "convert":
        info = read_video(out, exe)
    return out, info, todo


# ------------------------------------------------------------------------------------------------
# Photos
# ------------------------------------------------------------------------------------------------

IG_TALLEST, IG_WIDEST = 0.8, 1.91     # width / height that Instagram takes for a photo


def open_image(content: bytes) -> Image.Image:
    """The photo the right way up. Raises if it isn't one."""
    return ImageOps.exif_transpose(Image.open(BytesIO(content)))


def fits_instagram(w: int, h: int) -> bool:
    return not (w and h) or IG_TALLEST <= round(w / h, 3) <= IG_WIDEST


def fit_for_instagram(content: bytes) -> bytes:
    """The whole photo on white, just wide or tall enough for Instagram. Nothing is cut off."""
    img = open_image(content).convert("RGB")
    w, h = img.size
    if fits_instagram(w, h):
        return content
    size = (-(-h * 4 // 5), h) if w / h < IG_TALLEST else (w, int(-(-w // IG_WIDEST)))
    page = Image.new("RGB", size, (255, 255, 255))
    page.paste(img, ((size[0] - w) // 2, (size[1] - h) // 2))
    out = BytesIO()
    page.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()
