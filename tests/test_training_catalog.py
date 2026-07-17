import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import server


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class TrainingCatalogTests(unittest.TestCase):
    def catalog(self):
        with patch.object(server, "library_names", return_value=set()):
            return server.api_training()

    def test_catalog_covers_two_four_six_and_switch_training(self):
        payload = self.catalog()
        covered = {pattern for track in payload["tracks"] for pattern in track["patterns"]}

        self.assertTrue({"two", "four", "six", "switch"}.issubset(covered))
        self.assertTrue(payload["bundledAudio"])

    def test_bundled_originals_and_external_search_hints_have_distinct_actions(self):
        tracks = self.catalog()["tracks"]
        ids = [track["id"] for track in tracks]

        self.assertEqual(len(ids), len(set(ids)))
        bundled = [track for track in tracks if track["bundled"]]
        external = [track for track in tracks if not track["bundled"]]
        self.assertEqual(len(bundled), 3)

        for track in bundled:
            self.assertEqual(track["artist"], "SwimTunes")
            self.assertTrue(track["audioUrl"].endswith("/audio"))
            self.assertTrue(track["fileName"].endswith(".mp3"))
            self.assertNotIn("audioFile", track)
            self.assertNotIn("sourceUrl", track)

        for track in external:
            self.assertTrue(track["searchQuery"])
            self.assertTrue(track["sourceUrl"].startswith("https://www.xiaohongshu.com/explore/"))
            self.assertNotIn("audioUrl", track)

    def test_featured_catalog_is_the_three_bundled_originals(self):
        featured = {track["id"] for track in self.catalog()["tracks"] if track["featured"]}

        self.assertEqual(
            featured,
            {"swimtunes-longline", "swimtunes-cruise", "swimtunes-surge"},
        )

    def test_bundled_audio_is_decodable_320k_mp3(self):
        for track in server.TRAINING_TRACKS:
            if not track.get("audioFile"):
                continue
            path = server.TRAINING_AUDIO_DIR / track["audioFile"]
            self.assertTrue(path.is_file(), path)
            self.assertGreater(path.stat().st_size, 3_000_000)
            self.assertTrue(server.probe_audio(path).startswith("mp3"))
            with server.av.open(str(path)) as container:
                stream = next(candidate for candidate in container.streams if candidate.type == "audio")
                self.assertEqual(stream.codec_context.sample_rate, 44_100)
                self.assertEqual(stream.codec_context.channels, 2)
                self.assertEqual(stream.codec_context.bit_rate, 320_000)

    def test_audio_endpoint_and_device_import_use_the_bundled_master(self):
        track = server.bundled_training_track("swimtunes-longline")
        source = server.bundled_training_audio_path(track)
        response = server.api_training_audio(track["id"])

        self.assertEqual(Path(response.path), source)
        self.assertEqual(response.media_type, "audio/mpeg")

        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / "SWIM PRO 2"
            (device / server.DEVICE_MUSIC_SUBDIR).mkdir(parents=True)
            with patch.object(server, "device_root", return_value=device):
                result = server.api_import_training(track["id"])

            imported = device / server.DEVICE_MUSIC_SUBDIR / track["fileName"]
            self.assertEqual(result, {"ok": True, "name": track["fileName"]})
            self.assertEqual(imported.read_bytes(), source.read_bytes())

    def test_unknown_or_external_track_cannot_use_bundled_audio_endpoint(self):
        for track_id in ("missing", "havana"):
            with self.assertRaises(HTTPException) as raised:
                server.api_training_audio(track_id)
            self.assertEqual(raised.exception.status_code, 404)

    def test_public_generators_do_not_use_macos_system_voices(self):
        for path in (PROJECT_ROOT / "scripts").glob("generate_*training*.py"):
            source = path.read_text()
            self.assertNotIn("/usr/bin/say", source)
            self.assertNotIn("render_voice", source)
            self.assertNotIn("Tingting", source)


if __name__ == "__main__":
    unittest.main()
