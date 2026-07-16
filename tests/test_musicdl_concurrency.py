import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from backend import server


class TrackingClient:
    def __init__(self):
        self.active = 0
        self.peak = 0
        self.state_lock = threading.Lock()

    def search(self, _query):
        with self.state_lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.04)
        with self.state_lock:
            self.active -= 1
        return {source: [] for source in server.SOURCES}


class MusicdlConcurrencyTests(unittest.TestCase):
    def test_searches_are_serialized_around_global_output_redirection(self):
        client = TrackingClient()
        start = threading.Barrier(3)

        def search(query):
            start.wait()
            return server.api_search(query)

        with (
            patch.object(server, "get_client", return_value=client),
            patch.object(server, "library_names", return_value=set()),
            patch.object(server, "downloaded_files", return_value=[]),
            patch.object(server, "qq_cookies", return_value=""),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            futures = [pool.submit(search, "first"), pool.submit(search, "second")]
            start.wait()
            results = [future.result() for future in futures]

        self.assertEqual(results, [{"results": []}, {"results": []}])
        self.assertEqual(client.peak, 1)


if __name__ == "__main__":
    unittest.main()
