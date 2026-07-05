#!/usr/bin/env python3
"""OpenSwim 泳池曲库 — local web app.

Search (musicdl) -> preview/download -> import into the headphones' qqmusic/
directory over USB mass storage. VIP cookies are optional; without them QQ
returns 60-second preview files.
"""

import contextlib
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

MUSICDL_PROJECT = Path(os.environ.get("MUSICDL_PROJECT", "/Volumes/MBP-Dev/Projects/musicdl"))
SOURCES = [s.strip() for s in os.environ.get("OPENSWIM_SOURCES", "QQMusicClient").split(",") if s.strip()]
DOWNLOADS_DIR = Path(os.environ.get("OPENSWIM_DOWNLOADS", str(Path.home() / "Music" / "OpenSwimWebApp"))).expanduser()
DEVICE_GLOB = "/Volumes/SWIM*"
DEVICE_MUSIC_SUBDIR = "qqmusic"
COOKIES_FILE = Path.home() / ".config" / "shokzctl" / "qq_cookies.txt"
# Formats the OpenSwim Pro 2 can play (from the official app's own copy). Any
# other format (notably the OGG that QQ often returns) is transcoded to MP3 so
# the track is still playable on the headphones.
SUPPORTED_EXTS = {".mp3", ".flac", ".wav", ".aac", ".m4a", ".ape"}

app = FastAPI(title="OpenSwim 泳池曲库")

# The Tauri splash is served from the tauri:// origin and probes this backend
# cross-origin; without CORS headers the browser hides the response from JS and
# the splash never redirects. Loopback-only, so allowing any origin is fine.
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_musicdl_lock = threading.Lock()
_client = None
_songs: dict[str, object] = {}
_song_seq = 0


def qq_cookies() -> str:
    env = os.environ.get("QQ_MUSIC_COOKIES", "").strip()
    if env:
        return env
    if COOKIES_FILE.is_file():
        return COOKIES_FILE.read_text().strip()
    return ""


def get_client():
    """Lazy-load musicdl once; one client for search + download."""
    global _client
    with _musicdl_lock:
        if _client is not None:
            return _client
        sys.path.insert(0, str(MUSICDL_PROJECT))
        import logging as _logging

        _logging.getLogger("musicdl").disabled = True
        from musicdl import musicdl

        DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
        cfg = {source: {"work_dir": str(DOWNLOADS_DIR)} for source in SOURCES}
        cookies = qq_cookies()
        if cookies and "QQMusicClient" in cfg:
            cfg["QQMusicClient"].update(
                {
                    "default_search_cookies": cookies,
                    "default_download_cookies": cookies,
                }
            )
        _client = musicdl.MusicClient(music_sources=SOURCES, init_music_clients_cfg=cfg)
        return _client


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r'[/\\:*?"<>|\x00-\x1f]', " ", name)
    return re.sub(r"\s+", " ", cleaned).strip()


def device_root() -> Path | None:
    import glob

    for volume in sorted(glob.glob(DEVICE_GLOB)):
        candidate = Path(volume)
        if (candidate / DEVICE_MUSIC_SUBDIR).is_dir():
            return candidate
    return None


def device_info() -> dict:
    root = device_root()
    if root is None:
        return {"mounted": False}
    stat = os.statvfs(root)
    return {
        "mounted": True,
        "name": root.name,
        "path": str(root),
        "freeBytes": stat.f_bavail * stat.f_frsize,
        "totalBytes": stat.f_blocks * stat.f_frsize,
    }


def library_names() -> set[str]:
    root = device_root()
    if root is None:
        return set()
    return {p.name for p in (root / DEVICE_MUSIC_SUBDIR).iterdir() if p.is_file() and not p.name.startswith(".")}


def downloaded_files() -> list[Path]:
    if not DOWNLOADS_DIR.is_dir():
        return []
    return sorted(
        (p for p in DOWNLOADS_DIR.iterdir() if p.is_file() and not p.name.startswith(".")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


@app.get("/api/status")
def api_status():
    return {
        "device": device_info(),
        "vip": bool(qq_cookies()),
        "downloadsDir": str(DOWNLOADS_DIR),
        "sources": SOURCES,
    }


class LoginRequest(BaseModel):
    cookies: str


@app.post("/api/login")
def api_login(req: LoginRequest):
    """Save QQ Music cookies harvested from the login window and drop the
    cached client so the next search/download runs authenticated (full songs
    instead of 60s previews)."""
    global _client
    cookies = req.cookies.strip()
    if not cookies:
        raise HTTPException(400, "空的登录信息")
    COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
    COOKIES_FILE.write_text(cookies)
    with _musicdl_lock:
        _client = None
    return {"ok": True, "vip": True}


@app.post("/api/logout")
def api_logout():
    global _client
    if COOKIES_FILE.is_file():
        COOKIES_FILE.unlink()
    with _musicdl_lock:
        _client = None
    return {"ok": True, "vip": False}


@app.get("/api/search")
def api_search(q: str, limit: int = 30):
    global _song_seq
    client = get_client()
    with open(os.devnull, "w") as devnull, contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
        results_by_source = client.search(q)

    library = library_names()
    local = {p.name for p in downloaded_files()}
    rows = []
    for source in SOURCES:
        for song in results_by_source.get(source, []):
            if not getattr(song, "with_valid_download_url", False):
                continue
            _song_seq += 1
            song_id = str(_song_seq)
            _songs[song_id] = song
            title = song.song_name or ""
            singers = song.singers or ""
            guess = f"{sanitize_name(title)} - {sanitize_name(singers)}"
            rows.append(
                {
                    "id": song_id,
                    "title": title,
                    "singers": singers,
                    "album": "" if (song.album or "").upper() == "NULL" else (song.album or ""),
                    "ext": song.ext or "",
                    "fileSize": song.file_size or "",
                    "duration": song.duration or "",
                    "source": song.source or "",
                    "cached": any(name.rsplit(".", 1)[0] == guess for name in local),
                    "imported": any(name.rsplit(".", 1)[0] == guess for name in library),
                }
            )
            if len(rows) >= limit:
                break
        if len(rows) >= limit:
            break
    return {"results": rows}


class FetchRequest(BaseModel):
    id: str


@app.post("/api/fetch")
def api_fetch(req: FetchRequest):
    song = _songs.get(req.id)
    if song is None:
        raise HTTPException(404, "结果已过期,请重新搜索")

    title = sanitize_name(song.song_name or "未知")
    singers = sanitize_name(song.singers or "")
    base = f"{title} - {singers}".strip(" -")

    for existing in downloaded_files():
        if existing.name.rsplit(".", 1)[0] == base:
            return file_entry(existing)

    client = get_client()
    with open(os.devnull, "w") as devnull, contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
        downloaded = client.download([song])

    save_path = None
    for item in downloaded:
        path = getattr(item, "save_path", None)
        if path and Path(path).is_file():
            save_path = Path(path)
            break
    if save_path is None:
        raise HTTPException(502, "下载失败:没有产生本地文件")

    target = DOWNLOADS_DIR / f"{base}{save_path.suffix.lower()}"
    if save_path.resolve() != target.resolve():
        shutil.move(str(save_path), target)
    # musicdl nests downloads in source/timestamp dirs; tidy empty leftovers.
    with contextlib.suppress(OSError):
        parent = save_path.parent
        while parent != DOWNLOADS_DIR and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent

    if target.suffix.lower() not in SUPPORTED_EXTS:
        target = transcode_to_mp3(target)
    return file_entry(target)


def transcode_to_mp3(src: Path) -> Path:
    """Convert an unsupported format (e.g. OGG) to 320k MP3 so it plays on the
    headphones. Returns the new path; falls back to the original on failure."""
    dst = src.with_suffix(".mp3")
    if dst.exists() and dst != src:
        dst.unlink()
    result = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-c:a", "libmp3lame", "-b:a", "320k", str(dst)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not dst.is_file():
        return src
    src.unlink(missing_ok=True)
    return dst


def file_entry(path: Path) -> dict:
    size = path.stat().st_size
    return {
        "name": path.name,
        "size": size,
        "url": f"/media/{quote(path.name)}",
        # QQ anonymous downloads are ~60s previews; a full track is bigger.
        "probablyPreview": size < 3_000_000 and path.suffix.lower() in {".mp3", ".m4a"},
        "imported": path.name in library_names(),
    }


@app.get("/media/{name}")
def api_media(name: str):
    path = DOWNLOADS_DIR / name
    if path.parent != DOWNLOADS_DIR or not path.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(path)


@app.get("/api/downloads")
def api_downloads():
    library = library_names()
    return {
        "files": [
            {
                "name": p.name,
                "size": p.stat().st_size,
                "url": f"/media/{quote(p.name)}",
                "imported": p.name in library,
            }
            for p in downloaded_files()
        ]
    }


@app.delete("/api/downloads")
def api_delete_download(name: str):
    path = DOWNLOADS_DIR / name
    if path.parent != DOWNLOADS_DIR or not path.is_file():
        raise HTTPException(404, "本地文件不存在")
    path.unlink()
    return {"ok": True}


@app.get("/api/library")
def api_library():
    root = device_root()
    if root is None:
        return {"mounted": False, "tracks": []}
    music_dir = root / DEVICE_MUSIC_SUBDIR
    clean_appledouble(music_dir)  # sweep phantom sidecars each time we look
    tracks = []
    for p in sorted(music_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if p.is_file() and not p.name.startswith("."):
            tracks.append({"name": p.name, "size": p.stat().st_size, "mtime": int(p.stat().st_mtime)})
    info = device_info()
    info["tracks"] = tracks
    return info


class ImportRequest(BaseModel):
    name: str


def clean_appledouble(directory: Path):
    """Remove macOS AppleDouble `._*` sidecars. The headphones' music scanner
    lists them as phantom (unplayable) tracks, so they must not linger in
    qqmusic/."""
    with contextlib.suppress(OSError):
        for p in directory.glob("._*"):
            p.unlink(missing_ok=True)


@app.post("/api/import")
def api_import(req: ImportRequest):
    root = device_root()
    if root is None:
        raise HTTPException(409, "耳机未通过 USB 连接")
    source = DOWNLOADS_DIR / req.name
    if source.parent != DOWNLOADS_DIR or not source.is_file():
        raise HTTPException(404, "本地文件不存在")
    music_dir = root / DEVICE_MUSIC_SUBDIR
    target = music_dir / req.name
    free = os.statvfs(root).f_bavail * os.statvfs(root).f_frsize
    if source.stat().st_size > free:
        raise HTTPException(507, "耳机剩余空间不足")
    # copy (not copy2): copy2 preserves xattrs, which makes macOS write a `._`
    # AppleDouble sidecar on the device's FAT/NTFS volume that the headphones
    # then show as a phantom song.
    shutil.copy(source, target)
    clean_appledouble(music_dir)
    return {"ok": True, "name": req.name}


@app.delete("/api/library")
def api_delete(name: str):
    root = device_root()
    if root is None:
        raise HTTPException(409, "耳机未通过 USB 连接")
    music_dir = root / DEVICE_MUSIC_SUBDIR
    target = music_dir / name
    if target.parent != music_dir or not target.is_file():
        raise HTTPException(404, "耳机上没有这个文件")
    target.unlink()
    (music_dir / f"._{name}").unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/eject")
def api_eject():
    root = device_root()
    if root is None:
        raise HTTPException(409, "耳机未连接")
    result = subprocess.run(["diskutil", "eject", str(root)], capture_output=True, text=True)
    if result.returncode != 0:
        raise HTTPException(500, f"弹出失败: {result.stderr.strip()}")
    return {"ok": True}


@app.exception_handler(Exception)
def on_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": str(exc)})


# Static UI location: PyInstaller bundle (sys._MEIPASS/static) in the frozen
# app, ../web when running from the repo.
_static_candidates = [
    Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "static",
    Path(__file__).parent.parent / "web",
]
_static_dir = next((p for p in _static_candidates if p.is_dir()), _static_candidates[0])
app.mount("/", StaticFiles(directory=_static_dir, html=True), name="static")

def _exit_when_orphaned():
    """The Tauri shell owns this process; if the shell dies by any path
    (quit, crash, force kill), our parent becomes launchd (pid 1) — exit."""
    import time

    def loop():
        while True:
            if os.getppid() == 1:
                os._exit(0)
            time.sleep(2)

    threading.Thread(target=loop, daemon=True).start()


def _port_in_use(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("OPENSWIM_PORT", "8329"))
    # A stale backend from a previous run would keep the port and make the new
    # launch look hung. If something already answers on 8329, assume it's a
    # usable backend and exit quietly so the shell's splash redirects to it.
    if _port_in_use(port):
        sys.exit(0)
    if getattr(sys, "frozen", False):
        _exit_when_orphaned()
    uvicorn.run(app, host="127.0.0.1", port=port)
