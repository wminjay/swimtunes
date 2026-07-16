import unittest

from backend import server


class TrainingCatalogTests(unittest.TestCase):
    def test_catalog_covers_two_four_and_switch_training(self):
        payload = server.api_training()
        tracks = payload["tracks"]
        covered = {pattern for track in tracks for pattern in track["patterns"]}

        self.assertTrue({"two", "four", "switch"}.issubset(covered))
        self.assertFalse(payload["bundledAudio"])

    def test_catalog_entries_are_unique_search_hints_with_sources(self):
        tracks = server.api_training()["tracks"]
        ids = [track["id"] for track in tracks]

        self.assertEqual(len(ids), len(set(ids)))
        for track in tracks:
            self.assertTrue(track["title"])
            self.assertTrue(track["searchQuery"])
            self.assertTrue(track["patterns"])
            self.assertTrue(track["sourceUrl"].startswith("https://www.xiaohongshu.com/explore/"))
            self.assertNotIn("audioUrl", track)
            self.assertNotIn("downloadUrl", track)

    def test_featured_catalog_has_one_entry_for_each_primary_experience(self):
        featured = {track["id"] for track in server.api_training()["tracks"] if track["featured"]}

        self.assertEqual(featured, {"next-second", "havana", "voices-of-spring"})


if __name__ == "__main__":
    unittest.main()
