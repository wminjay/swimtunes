import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
from fastapi import HTTPException

from backend import server


def write_silent_audio(
    path: Path,
    *,
    codec: str,
    container_format: str,
    sample_rate: int = 48_000,
) -> None:
    """Create a short real audio fixture without relying on an ffmpeg binary."""
    with av.open(str(path), mode="w", format=container_format) as container:
        stream = container.add_stream(codec, rate=sample_rate)
        stream.layout = "mono"
        frame = av.AudioFrame(format="s16", layout="mono", samples=sample_rate // 10)
        frame.sample_rate = sample_rate
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)


class AudioConversionTests(unittest.TestCase):
    def test_ogg_is_converted_to_320k_mp3(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "song.ogg"
            write_silent_audio(source, codec="libopus", container_format="ogg")

            result = server.ensure_device_compatible(source)

            self.assertEqual(result.suffix, ".mp3")
            self.assertFalse(source.exists())
            with av.open(str(result)) as container:
                stream = next(stream for stream in container.streams if stream.type == "audio")
                self.assertTrue(stream.codec_context.name.startswith("mp3"))
                self.assertEqual(stream.codec_context.bit_rate, 320_000)

    def test_unsupported_lossless_audio_is_converted_to_flac(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "song.aiff"
            write_silent_audio(source, codec="pcm_s16be", container_format="aiff", sample_rate=96_000)

            result = server.ensure_device_compatible(source)

            self.assertEqual(result.suffix, ".flac")
            self.assertFalse(source.exists())
            self.assertEqual(server.probe_audio(result), "flac")

    def test_supported_audio_is_kept_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "song.mp3"
            write_silent_audio(source, codec="libmp3lame", container_format="mp3")

            result = server.ensure_device_compatible(source)

            self.assertEqual(result, source)
            self.assertTrue(source.exists())

    def test_supported_suffix_does_not_hide_unsupported_codec(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "mislabelled.mp3"
            write_silent_audio(source, codec="libopus", container_format="ogg")

            result = server.ensure_device_compatible(source)

            self.assertEqual(result, source)
            self.assertTrue(source.exists())
            self.assertTrue(server.probe_audio(source).startswith("mp3"))

    def test_invalid_audio_is_rejected_without_deleting_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "broken.ogg"
            source.write_bytes(b"not an audio file")

            with self.assertRaises(server.AudioConversionError):
                server.ensure_device_compatible(source)

            self.assertTrue(source.exists())
            self.assertFalse(source.with_suffix(".mp3").exists())

    def test_cached_ogg_is_converted_before_fetch_returns_it(self):
        with tempfile.TemporaryDirectory() as directory:
            downloads = Path(directory)
            source = downloads / "Cached - Singer.ogg"
            write_silent_audio(source, codec="libopus", container_format="ogg")
            song = SimpleNamespace(song_name="Cached", singers="Singer")

            with (
                patch.object(server, "DOWNLOADS_DIR", downloads),
                patch.object(server, "library_names", return_value=set()),
                patch.object(server, "qq_cookies", return_value=""),
                patch.dict(server._songs, {"cached": song}, clear=True),
            ):
                result = server.api_fetch(server.FetchRequest(id="cached"))

            self.assertEqual(result["name"], "Cached - Singer.mp3")
            self.assertFalse(source.exists())
            self.assertTrue((downloads / result["name"]).exists())

    def test_import_boundary_converts_ogg_before_copying(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            downloads = root / "downloads"
            device = root / "SWIM PRO 2"
            music_dir = device / server.DEVICE_MUSIC_SUBDIR
            downloads.mkdir()
            music_dir.mkdir(parents=True)
            source = downloads / "Workout.ogg"
            write_silent_audio(source, codec="libopus", container_format="ogg")

            with (
                patch.object(server, "DOWNLOADS_DIR", downloads),
                patch.object(server, "device_root", return_value=device),
            ):
                result = server.api_import(server.ImportRequest(name=source.name))

            self.assertEqual(result["name"], "Workout.mp3")
            self.assertTrue((music_dir / "Workout.mp3").exists())
            self.assertFalse((music_dir / "Workout.ogg").exists())

    def test_conversion_failure_blocks_import(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            downloads = root / "downloads"
            device = root / "SWIM PRO 2"
            music_dir = device / server.DEVICE_MUSIC_SUBDIR
            downloads.mkdir()
            music_dir.mkdir(parents=True)
            source = downloads / "Broken.ogg"
            source.write_bytes(b"not an audio file")

            with (
                patch.object(server, "DOWNLOADS_DIR", downloads),
                patch.object(server, "device_root", return_value=device),
                self.assertRaises(HTTPException) as raised,
            ):
                server.api_import(server.ImportRequest(name=source.name))

            self.assertEqual(raised.exception.status_code, 500)
            self.assertEqual(list(music_dir.iterdir()), [])
            self.assertTrue(source.exists())


if __name__ == "__main__":
    unittest.main()
