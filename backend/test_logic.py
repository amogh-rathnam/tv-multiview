import json
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import numpy as np
import server
from pipeline import tiles


class LogicTests(unittest.TestCase):
    def test_catalog_retains_alternates(self):
        catalog = server.parse_catalog(json.dumps([{
            "label": "Game", "sport": "nfl", "url": "https://cdn.example/game.m3u8",
            "alts": [{"label": "Second", "url": "https://cdn.example/alt.m3u8"}],
        }]))
        self.assertEqual(catalog[0]["alts"][0]["url"], "https://cdn.example/alt.m3u8")
        self.assertEqual(catalog[0]["id"], 0)

    def test_catalog_rejects_local_file_sources(self):
        with self.assertRaises(ValueError):
            server.parse_catalog('[{"label":"File","url":"file:///example.m3u8"}]')

    def test_every_layout_fills_frame_exactly_without_overlap(self):
        for count in (1, 2, 3, 4):
            coverage = np.zeros((1080, 1920), dtype=np.uint8)
            for x, y, w, h in tiles(count):
                coverage[y:y+h, x:x+w] += 1
            self.assertTrue(np.all(coverage == 1), count)

    def test_invalid_selection_does_not_change_existing_state(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(server, 'RUN', Path(directory)):
            engine = server.Compositor()
            engine.catalog = [{'label': 'Game', 'id': 0}]
            before = dict(engine.state)
            with self.assertRaises(ValueError):
                engine.configure({'channels': [{'id': 4}], 'audio': 0})
            self.assertEqual(engine.state, before)


if __name__ == '__main__':
    unittest.main()
