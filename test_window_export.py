import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import receiver


class ExportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / "ai_window.json"
        self.target.write_text('{"old": true}')
        target = patch.object(receiver, "AI_WINDOW_FILE", self.target)
        target.start()
        self.addCleanup(target.stop)

    def test_transient_lock(self):
        original = Path.replace
        calls = []

        def locked(src, dest):
            calls.append(src)
            if len(calls) < 3:
                raise PermissionError("WinError 5")
            return original(src, dest)

        with patch.object(Path, "replace", locked):
            self.assertTrue(receiver.publish({"frame": 1}))
        self.assertEqual(len(calls), 3)
        self.assertEqual(json.loads(self.target.read_text()), {"frame": 1})

    def test_persistent_lock_then_recovery(self):
        with patch.object(Path, "replace", side_effect=PermissionError("locked")):
            self.assertFalse(receiver.publish({"frame": 1}))
        self.assertEqual(json.loads(self.target.read_text()), {"old": True})
        self.assertEqual(list(self.target.parent.glob("*.tmp")), [])
        self.assertTrue(receiver.publish({"frame": 2}))
        self.assertEqual(json.loads(self.target.read_text()), {"frame": 2})

    def test_blocked_temp_creation(self):
        with patch.object(tempfile, "NamedTemporaryFile", side_effect=PermissionError("denied")):
            self.assertFalse(receiver.publish({"frame": 3}))
        self.assertEqual(json.loads(self.target.read_text()), {"old": True})
