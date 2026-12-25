import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review_priority as priority


class Priority(unittest.TestCase):
    def test_recheck_only_after_success_and_delay(self):
        self.assertEqual(priority.due([], 0), 600)
        history = [{"status": "TIMEOUT", "seconds": 600, "at": 0}]
        self.assertEqual(priority.due(history, 100), 0)
        self.assertEqual(priority.due(history, 3600), 600)
        history.append({"status": "PLAYS", "seconds": 600, "at": 4200})
        self.assertEqual(priority.due(history, 5999), 0)
        self.assertEqual(priority.due(history, 6000), 120)
        history.append({"status": "PLAYS", "seconds": 120, "at": 6120})
        self.assertEqual(priority.due(history, 86400), 0)
