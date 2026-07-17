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
import tempfile
import threading
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import quote

import av
import requests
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
QQ_LOGIN_INFO_URL = "https://u.y.qq.com/cgi-bin/musicu.fcg"
AUTH_CHECK_INTERVAL_SECONDS = 60.0
_assets_candidates = [
    Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "assets",
    Path(__file__).parent.parent / "assets",
]
ASSETS_DIR = next((path for path in _assets_candidates if path.is_dir()), _assets_candidates[0])
TRAINING_AUDIO_DIR = ASSETS_DIR / "training"
# Formats the OpenSwim Pro 2 can play. Unsupported lossy audio (notably the OGG
# that QQ often returns) is transcoded to MP3; unsupported lossless audio is
# transcoded to FLAC. PyAV is bundled with musicdl, so conversion does not rely
# on a separately installed ffmpeg executable or the launch environment's PATH.
SUPPORTED_EXTS = {".mp3", ".flac", ".wav", ".aac", ".m4a", ".ape"}
LOSSLESS_CODECS = {
    "alac",
    "ape",
    "flac",
    "mlp",
    "shorten",
    "tak",
    "truehd",
    "tta",
    "wavpack",
    "wmalossless",
}
MP3_SAMPLE_RATES = (8_000, 11_025, 12_000, 16_000, 22_050, 24_000, 32_000, 44_100, 48_000)

# Curated rhythm references gathered from swimmers' training notes. These are
# search hints only: SwimTunes never bundles or fetches audio from Xiaohongshu.
# The existing music search/download path remains the only way a user obtains a
# track, so licensing and account rules stay exactly the same as normal search.
TRAINING_TRACKS = (
    {
        "id": "swimtunes-longline",
        "title": "长线",
        "artist": "SwimTunes",
        "patterns": ["two"],
        "patternLabel": "2",
        "rhythm": "96 BPM · 梦幻流行",
        "use": "二次腿长距离与伸展训练",
        "featured": True,
        "audioFile": "swimtunes-2-beat-longline.mp3",
        "fileName": "SwimTunes - 长线（二次腿）.mp3",
        "duration": "1:55",
    },
    {
        "id": "swimtunes-cruise",
        "title": "巡航",
        "artist": "SwimTunes",
        "patterns": ["four"],
        "patternLabel": "4",
        "rhythm": "116 BPM · 明亮流行",
        "use": "四次腿稳定配合与巡航训练",
        "featured": True,
        "audioFile": "swimtunes-4-beat-cruise.mp3",
        "fileName": "SwimTunes - 巡航（四次腿）.mp3",
        "duration": "2:06",
    },
    {
        "id": "swimtunes-surge",
        "title": "浪尖",
        "artist": "SwimTunes",
        "patterns": ["six"],
        "patternLabel": "6",
        "rhythm": "128 BPM · 推进流行",
        "use": "六次腿连续推进与加速训练",
        "featured": True,
        "audioFile": "swimtunes-6-beat-surge.mp3",
        "fileName": "SwimTunes - 浪尖（六次腿）.mp3",
        "duration": "1:55",
    },
    {
        "id": "next-second",
        "title": "下一秒",
        "artist": "张碧晨",
        "searchQuery": "下一秒 张碧晨",
        "patterns": ["two", "four", "switch"],
        "patternLabel": "2·4·6",
        "rhythm": "三拍律动",
        "use": "二次、四次、六次腿切换训练",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/68bed838000000001c00589b",
    },
    {
        "id": "havana",
        "title": "Havana",
        "artist": "Camila Cabello",
        "searchQuery": "Havana",
        "patterns": ["four"],
        "patternLabel": "4",
        "rhythm": "稳定重拍",
        "use": "四次腿配合练习",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/6976f2d7000000001a02fdd3",
    },
    {
        "id": "dancing-with-my-phone",
        "title": "Dancing With My Phone",
        "artist": "HYBS",
        "searchQuery": "Dancing With My Phone",
        "patterns": ["two"],
        "patternLabel": "2",
        "rhythm": "均匀律动",
        "use": "二次腿连续游",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/696a1d0a000000001a0333cb",
    },
    {
        "id": "shanghai-1943",
        "title": "上海一九四三",
        "artist": "周杰伦",
        "searchQuery": "上海一九四三 周杰伦",
        "patterns": ["two", "four", "switch"],
        "patternLabel": "2·4·6",
        "rhythm": "三拍律动",
        "use": "切换训练备选曲",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/68bed838000000001c00589b",
    },
    {
        "id": "voices-of-spring",
        "title": "春之声圆舞曲",
        "artist": "小约翰·施特劳斯",
        "searchQuery": "春之声圆舞曲 小约翰施特劳斯",
        "patterns": ["two"],
        "patternLabel": "2",
        "rhythm": "圆舞曲",
        "use": "长距离二次腿",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/6a13ce7100000000370341a0",
    },
    {
        "id": "vienna-woods",
        "title": "维也纳森林圆舞曲",
        "artist": "小约翰·施特劳斯",
        "searchQuery": "维也纳森林圆舞曲 小约翰施特劳斯",
        "patterns": ["two"],
        "patternLabel": "2",
        "rhythm": "圆舞曲",
        "use": "长距离二次腿",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/6a13ce7100000000370341a0",
    },
    {
        "id": "way-down-we-go",
        "title": "Way Down We Go",
        "artist": "KALEO",
        "searchQuery": "Way Down We Go KALEO",
        "patterns": ["two"],
        "patternLabel": "2",
        "rhythm": "低 BPM",
        "use": "长距离拉长游",
        "featured": False,
        "sourceUrl": "https://www.xiaohongshu.com/explore/66a75c5e0000000027013ebf",
    },
)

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

# musicdl drives Rich through process-global stdout/stderr. A re-entrant lock
# protects both the cached client and every operation that redirects those
# streams; concurrent searches would otherwise close each other's output file.
_musicdl_lock = threading.RLock()
_auth_lock = threading.RLock()
_client = None
_songs: dict[str, object] = {}
_song_seq = 0
_auth_state = "unchecked"
_auth_checked_at = 0.0


def qq_cookies() -> str:
    env = os.environ.get("QQ_MUSIC_COOKIES", "").strip()
    if env:
        return env
    if COOKIES_FILE.is_file():
        return COOKIES_FILE.read_text().strip()
    return ""


def reset_music_client():
    global _client
    with _musicdl_lock:
        _client = None


def reset_auth_validation(state: str = "unchecked"):
    """Reset the in-memory probe result after login/logout and in tests."""
    global _auth_state, _auth_checked_at
    with _auth_lock:
        _auth_state = state
        _auth_checked_at = 0.0


def parse_cookie_string(raw: str) -> dict[str, str]:
    parsed = SimpleCookie()
    parsed.load(raw)
    return {name: morsel.value for name, morsel in parsed.items() if morsel.value}


def probe_qq_session(raw_cookies: str) -> bool:
    """Ask QQ's login-info API whether the saved browser session is alive."""
    cookies = parse_cookie_string(raw_cookies)
    if not cookies:
        return False
    uin = cookies.get("wxuin") or cookies.get("uin") or cookies.get("musicid") or "0"
    payload = {
        "comm": {"ct": 24, "cv": 0, "format": "json", "uin": uin},
        "req_0": {
            "module": "music.UserInfo.userInfoServer",
            "method": "GetLoginUserInfo",
            "param": {},
        },
    }
    response = requests.post(
        QQ_LOGIN_INFO_URL,
        json=payload,
        cookies=cookies,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://y.qq.com/"},
        timeout=(3.05, 6),
    )
    response.raise_for_status()
    result = response.json()
    request_result = result.get("req_0") or {}
    data = request_result.get("data") or {}
    info = data.get("info") or {}
    return (
        result.get("code") == 0
        and request_result.get("code") == 0
        and data.get("errMsg") == "OK"
        and isinstance(info, dict)
        and bool(info)
    )


def qq_session_status(*, force: bool = False) -> tuple[bool, str]:
    """Return (logged_in, state), preserving cookies on network uncertainty.

    States are valid, unknown, expired, and logged_out. Only an unambiguous
    response from QQ can expire a session; timeouts/offline use ``unknown`` so
    a transient network issue never signs the user out.
    """
    global _auth_state, _auth_checked_at
    reset_client = False
    with _auth_lock:
        raw = qq_cookies()
        if not raw:
            if _auth_state != "expired":
                _auth_state = "logged_out"
            return False, _auth_state

        now = time.monotonic()
        if (
            not force
            and _auth_state in {"valid", "unknown", "expired"}
            and now - _auth_checked_at < AUTH_CHECK_INTERVAL_SECONDS
        ):
            return _auth_state in {"valid", "unknown"}, _auth_state

        try:
            valid = probe_qq_session(raw)
        except Exception:
            # Endpoint/network failures are not proof of logout. Keep the
            # session and retry after the cache interval or on the next action.
            _auth_state = "unknown"
            _auth_checked_at = now
            return True, _auth_state

        _auth_checked_at = now
        if valid:
            _auth_state = "valid"
            return True, _auth_state

        _auth_state = "expired"
        if COOKIES_FILE.is_file():
            COOKIES_FILE.unlink()
        reset_client = True

    if reset_client:
        reset_music_client()
    return False, "expired"


def reject_expired_session_if_configured():
    """Validate a saved login before user-triggered QQ operations."""
    if not qq_cookies():
        return
    logged_in, state = qq_session_status(force=True)
    if not logged_in and state == "expired":
        raise HTTPException(401, "QQ 音乐登录已过期，请重新登录")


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


class AudioConversionError(RuntimeError):
    """An audio file could not be made playable on the headphones."""


def probe_audio(path: Path, *, require_decodable_frame: bool = True) -> str:
    """Return the first audio stream's codec name and reject unreadable files."""
    try:
        with av.open(str(path), mode="r") as container:
            stream = next((candidate for candidate in container.streams if candidate.type == "audio"), None)
            if stream is None:
                raise AudioConversionError(f"{path.name} 中没有音轨")
            codec = (stream.codec_context.name or "").lower()
            if not codec:
                raise AudioConversionError(f"无法识别 {path.name} 的音频编码")
            if require_decodable_frame and next(container.decode(stream), None) is None:
                raise AudioConversionError(f"{path.name} 中没有可解码的音频")
            return codec
    except AudioConversionError:
        raise
    except Exception as exc:
        raise AudioConversionError(f"无法读取音频 {path.name}: {exc}") from exc


def codec_matches_supported_extension(suffix: str, codec: str) -> bool:
    """Guard against an unsupported stream merely carrying a supported suffix."""
    suffix = suffix.lower()
    if suffix == ".mp3":
        return codec.startswith("mp3")
    if suffix == ".flac":
        return codec == "flac"
    if suffix == ".wav":
        return codec.startswith(("pcm_", "adpcm_"))
    if suffix == ".aac":
        return codec == "aac"
    if suffix == ".m4a":
        return codec in {"aac", "alac"}
    if suffix == ".ape":
        return codec == "ape"
    return False


def codec_is_lossless(codec: str) -> bool:
    return codec in LOSSLESS_CODECS or codec.startswith(("pcm_", "dsd_"))


def nearest_mp3_sample_rate(sample_rate: int | None) -> int:
    requested = sample_rate or 44_100
    return min(MP3_SAMPLE_RATES, key=lambda rate: (abs(rate - requested), -rate))


def transcode_audio(src: Path, source_codec: str) -> Path:
    """Atomically transcode unsupported audio using the PyAV bundled in the app."""
    lossless = codec_is_lossless(source_codec)
    output_suffix = ".flac" if lossless else ".mp3"
    output_format = "flac" if lossless else "mp3"
    output_codec = "flac" if lossless else "libmp3lame"
    dst = src.with_suffix(output_suffix)
    fd, temporary_name = tempfile.mkstemp(
        dir=src.parent,
        prefix=f".{src.stem}-",
        suffix=output_suffix,
    )
    os.close(fd)
    temporary = Path(temporary_name)

    try:
        with av.open(str(src), mode="r") as input_container:
            input_stream = next(
                (candidate for candidate in input_container.streams if candidate.type == "audio"),
                None,
            )
            if input_stream is None:
                raise AudioConversionError(f"{src.name} 中没有音轨")

            input_context = input_stream.codec_context
            input_rate = input_context.sample_rate or 44_100
            output_rate = input_rate if lossless else nearest_mp3_sample_rate(input_rate)
            input_channels = input_context.channels or 2
            output_layout = input_context.layout if lossless else ("mono" if input_channels == 1 else "stereo")

            with av.open(str(temporary), mode="w", format=output_format) as output_container:
                output_stream = output_container.add_stream(output_codec, rate=output_rate)
                output_stream.layout = output_layout
                if lossless:
                    input_sample_format = getattr(input_context.format, "name", "")
                    output_stream.codec_context.format = (
                        "s32"
                        if any(marker in input_sample_format for marker in ("24", "32", "64", "flt", "dbl"))
                        else "s16"
                    )
                else:
                    output_stream.bit_rate = 320_000

                with contextlib.suppress(Exception):
                    output_container.metadata.update(input_container.metadata)
                    output_stream.metadata.update(input_stream.metadata)

                decoded_frames = 0
                for frame in input_container.decode(input_stream):
                    frame.pts = None
                    decoded_frames += 1
                    for packet in output_stream.encode(frame):
                        output_container.mux(packet)
                for packet in output_stream.encode(None):
                    output_container.mux(packet)

                if decoded_frames == 0:
                    raise AudioConversionError(f"{src.name} 中没有可解码的音频")

        expected_codec = "flac" if lossless else "mp3"
        actual_codec = probe_audio(temporary)
        if not (actual_codec == expected_codec or (expected_codec == "mp3" and actual_codec.startswith("mp3"))):
            raise AudioConversionError(f"{src.name} 转码后编码异常: {actual_codec}")

        same_path = src.resolve() == dst.resolve()
        os.replace(temporary, dst)
        if not same_path:
            src.unlink(missing_ok=True)
        return dst
    except AudioConversionError:
        raise
    except Exception as exc:
        raise AudioConversionError(f"{src.name} 转码失败: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def ensure_device_compatible(path: Path) -> Path:
    """Return a verified supported file, converting it when necessary."""
    codec = probe_audio(path)
    if path.suffix.lower() in SUPPORTED_EXTS and codec_matches_supported_extension(path.suffix, codec):
        return path
    return transcode_audio(path, codec)


def compatible_audio_or_http_error(path: Path) -> Path:
    try:
        return ensure_device_compatible(path)
    except AudioConversionError as exc:
        raise HTTPException(500, f"音频转换失败: {exc}") from exc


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
    logged_in, auth_state = qq_session_status()
    return {
        "device": device_info(),
        "vip": logged_in,
        "authState": auth_state,
        "downloadsDir": str(DOWNLOADS_DIR),
        "sources": SOURCES,
    }


def bundled_training_track(track_id: str) -> dict:
    track = next((item for item in TRAINING_TRACKS if item["id"] == track_id), None)
    if track is None or not track.get("audioFile"):
        raise HTTPException(404, "没有这首内置训练曲")
    return track


def bundled_training_audio_path(track: dict) -> Path:
    path = TRAINING_AUDIO_DIR / track["audioFile"]
    if path.parent != TRAINING_AUDIO_DIR or not path.is_file():
        raise HTTPException(500, f"内置训练曲缺失: {track['title']}")
    return path


@app.get("/api/training")
def api_training():
    """Return built-in original tracks alongside external search hints."""
    library = library_names()
    tracks = []
    for source in TRAINING_TRACKS:
        item = {key: value for key, value in source.items() if key != "audioFile"}
        bundled = bool(source.get("audioFile"))
        item["bundled"] = bundled
        if bundled:
            item["audioUrl"] = f"/api/training/{quote(source['id'])}/audio"
            item["imported"] = source["fileName"] in library
        tracks.append(item)
    return {
        "tracks": tracks,
        "bundledAudio": True,
        "notice": "腿数是每个完整划臂周期的踢腿次数，不等于歌曲拍号；内置曲为 SwimTunes 原创纯音乐。",
    }


@app.get("/api/training/{track_id}/audio")
def api_training_audio(track_id: str):
    track = bundled_training_track(track_id)
    return FileResponse(
        bundled_training_audio_path(track),
        media_type="audio/mpeg",
        filename=track["fileName"],
        content_disposition_type="inline",
    )


class LoginRequest(BaseModel):
    cookies: str


@app.post("/api/login")
def api_login(req: LoginRequest):
    """Save QQ Music cookies harvested from the login window and drop the
    cached client so the next search/download runs authenticated (full songs
    instead of 60s previews)."""
    cookies = req.cookies.strip()
    if not cookies:
        raise HTTPException(400, "空的登录信息")
    with _auth_lock:
        COOKIES_FILE.parent.mkdir(parents=True, exist_ok=True)
        COOKIES_FILE.write_text(cookies)
        reset_auth_validation()
    reset_music_client()
    logged_in, auth_state = qq_session_status(force=True)
    if not logged_in and auth_state == "expired":
        raise HTTPException(401, "QQ 音乐登录未生效，请重新扫码")
    return {"ok": True, "vip": logged_in, "authState": auth_state}


@app.post("/api/logout")
def api_logout():
    with _auth_lock:
        if COOKIES_FILE.is_file():
            COOKIES_FILE.unlink()
        reset_auth_validation("logged_out")
    reset_music_client()
    return {"ok": True, "vip": False, "authState": "logged_out"}


@app.get("/api/search")
def api_search(q: str, limit: int = 30):
    global _song_seq
    reject_expired_session_if_configured()
    with _musicdl_lock:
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
    reject_expired_session_if_configured()
    song = _songs.get(req.id)
    if song is None:
        raise HTTPException(404, "结果已过期,请重新搜索")

    title = sanitize_name(song.song_name or "未知")
    singers = sanitize_name(song.singers or "")
    base = f"{title} - {singers}".strip(" -")

    for existing in downloaded_files():
        if existing.name.rsplit(".", 1)[0] == base:
            return file_entry(compatible_audio_or_http_error(existing))

    with _musicdl_lock:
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

    target = compatible_audio_or_http_error(target)
    return file_entry(target)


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


def import_audio_file(source: Path, target_name: str | None = None) -> dict:
    root = device_root()
    if root is None:
        raise HTTPException(409, "耳机未通过 USB 连接")
    source = compatible_audio_or_http_error(source)
    music_dir = root / DEVICE_MUSIC_SUBDIR
    music_dir.mkdir(exist_ok=True)
    target = music_dir / (target_name or source.name)
    if target.parent != music_dir:
        raise HTTPException(400, "无效的目标文件名")
    stat = os.statvfs(root)
    free = stat.f_bavail * stat.f_frsize
    if source.stat().st_size > free:
        raise HTTPException(507, "耳机剩余空间不足")
    # copy (not copy2): copy2 preserves xattrs, which makes macOS write a `._`
    # AppleDouble sidecar on the device's FAT/NTFS volume that the headphones
    # then show as a phantom song.
    shutil.copy(source, target)
    clean_appledouble(music_dir)
    return {"ok": True, "name": target.name}


@app.post("/api/import")
def api_import(req: ImportRequest):
    source = DOWNLOADS_DIR / req.name
    if source.parent != DOWNLOADS_DIR or not source.is_file():
        raise HTTPException(404, "本地文件不存在")
    return import_audio_file(source)


@app.post("/api/training/{track_id}/import")
def api_import_training(track_id: str):
    track = bundled_training_track(track_id)
    return import_audio_file(bundled_training_audio_path(track), track["fileName"])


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
