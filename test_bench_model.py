import unittest
from unittest.mock import Mock
from datetime import datetime, timezone

from bench_model import DemoBuffer, predict
from config import DEVICE_IDS, FEATURE_NAMES
from test_window_builder import packet


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.b = DemoBuffer(0)
        for i in range(180):
            for device in DEVICE_IDS[:3]:
                if device == "HAND" and i == 40:
                    continue
                self.b.add(packet(device, i, 60), (i + .5) / 60)
        self.b.add(packet("LOWER_BACK", 1, 60), 2.99)
        self.payload = dict(status="waiting_for_complete_window", demo=self.b.snapshot(3),
                            feature_order=FEATURE_NAMES, nominal_sample_rate_hz=60,
                            generated_at=datetime.fromtimestamp(3, timezone.utc).isoformat())
        self.meta = dict(feature_order=FEATURE_NAMES, rate_hz=60, window_steps=180,
                         mean=[2]*24, scale=[2]*24, classes=["a", "b", "c"])

    def test_partial_inference(self):
        model = Mock()
        model.predict.return_value = [[.2, .3, .5]]
        self.assertEqual(predict(self.payload, model, self.meta, 3)["c"], .5)
        x = model.predict.call_args.args[0]
        self.assertEqual(x.shape, (1, 180, 24))
        self.assertTrue((x[:, :, 18:] == 0).all())
        self.assertEqual(x[0, 0, 0], -1)
        self.assertTrue((x[0, 40, 12:18] == 0).all())
        self.assertEqual(self.payload["demo"]["excluded"], ["LOWER_BACK"])

    def test_block_stale_stopped_or_insufficient(self):
        model = Mock()
        self.assertFalse(self.b.snapshot(3.5)["rows"])
        self.assertIsNone(predict(self.payload, model, self.meta, 6))
        self.payload["status"] = "receiver_stopped"
        self.assertIsNone(predict(self.payload, model, self.meta, 3))
        self.b.add(packet("HAND", 181, 50), 3)
        self.assertFalse(self.b.snapshot(3)["rows"])
        model.predict.assert_not_called()

    def test_bad_metadata(self):
        self.meta["rate_hz"] = 50
        with self.assertRaises(ValueError):
            predict(self.payload, Mock(), self.meta, 3)

    def test_rejoin(self):
        for i in range(180, 360):
            for device in DEVICE_IDS:
                self.b.add(packet(device, i, 60), (i + .5) / 60)
        self.assertEqual(self.b.snapshot(6)["excluded"], [])
