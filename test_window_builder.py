import unittest
from config import DEVICE_IDS, SENSOR_FIELDS, FEATURE_NAMES
from window_builder import WindowBuilder
from receiver import valid_packet


def packet(device, seq, rate=1):
    result = {"device_id": device, "sequence": seq,
              "timestamp_ms": round(seq * 1000 / rate), "sample_rate_hz": rate,
              "received_at": "2026-12-09T00:00:00+00:00"}
    result.update({f: DEVICE_IDS.index(device) * 10 + i for i, f in enumerate(SENSOR_FIELDS)})
    return result


def feed(builder, seq, start, rate=1, spacing=0.01):
    frames = []
    for i, device in enumerate(DEVICE_IDS):
        frames.extend(builder.add(packet(device, seq, rate), start + i * spacing))
    return frames


class WindowTests(unittest.TestCase):
    def test_complete_window_order_and_shape(self):
        b = WindowBuilder(1, 3)
        for i in range(1, 4):
            self.assertEqual(len(feed(b, i, i)), 1)
        result = b.snapshot(3.1, "now")
        self.assertEqual(result["status"], "complete_bench_window")
        self.assertEqual(len(result["model_input"]), 3)
        self.assertEqual(len(FEATURE_NAMES), 24)
        self.assertEqual(result["model_input"][0],
                         [d * 10 + i for d in range(4) for i in range(6)])

    def test_incomplete_window_and_pending_across_status(self):
        b = WindowBuilder(1, 1)
        b.add(packet(DEVICE_IDS[0], 1), 1.0)
        self.assertEqual(b.snapshot(1.1, "now")["model_input"], [])
        frames = []
        for i, device in enumerate(DEVICE_IDS[1:], 1):
            frames.extend(b.add(packet(device, 1), 1 + i * 0.1))
        self.assertEqual(len(frames), 1)
        self.assertEqual(b.snapshot(1.4, "now")["status"], "complete_bench_window")

    def test_stale_data_is_not_exported(self):
        b = WindowBuilder(1, 1)
        feed(b, 1, 1)
        self.assertEqual(b.snapshot(5, "now")["model_input"], [])

    def test_sequence_gap_clears_previous_window(self):
        b = WindowBuilder(1, 2)
        feed(b, 1, 1)
        feed(b, 2, 2)
        self.assertTrue(b.snapshot(2.1, "now")["model_input"])
        feed(b, 4, 4)
        self.assertFalse(b.snapshot(4.1, "now")["model_input"])

    def test_excessive_arrival_skew(self):
        b = WindowBuilder(1, 1, skew_ms=100)
        self.assertEqual(feed(b, 1, 1, spacing=0.2), [])
        self.assertEqual(b.snapshot(1.7, "now")["model_input"], [])

    def test_duplicate_not_reused(self):
        b = WindowBuilder(1, 1)
        feed(b, 1, 1)
        self.assertEqual(b.add(packet(DEVICE_IDS[0], 1), 1.2), [])

    def test_50_hz_shape(self):
        b = WindowBuilder(50, 3)
        for seq in range(1, 151):
            feed(b, seq, seq / 50, rate=50, spacing=0.001)
        result = b.snapshot(3.004, "now")
        self.assertEqual(len(result["model_input"]), 150)
        self.assertEqual(len(result["model_input"][0]), 24)

    def test_60_hz_shape(self):
        b = WindowBuilder(60, 3)
        for seq in range(1, 181):
            feed(b, seq, seq / 60, rate=60, spacing=0.001)
        result = b.snapshot(3.004, "now")
        self.assertEqual(result["status"], "complete_bench_window")
        self.assertEqual(len(result["model_input"]), 180)
        self.assertTrue(all(len(row) == 24 for row in result["model_input"]))
        self.assertTrue(valid_packet(packet(DEVICE_IDS[0], 1, 60)))

    def test_60_hz_delayed_device_timestamp_clears_window(self):
        b = WindowBuilder(60, 1)
        for seq in range(1, 61):
            feed(b, seq, seq / 60, rate=60, spacing=0.001)
        self.assertTrue(b.snapshot(1.004, "now")["model_input"])
        p = packet(DEVICE_IDS[0], 61, 60)
        p["timestamp_ms"] += 100
        b.add(p, 61 / 60)
        self.assertFalse(b.snapshot(61 / 60 + .001, "now")["model_input"])

    def test_60_hz_wifi_bursts(self):
        # Different uptime and sequence origins. Every tenth hand packet
        # arrives 21 ms late, just before its queued successor.
        b = WindowBuilder(60, 3)
        events = []
        for seq in range(1, 181):
            for i, device in enumerate(DEVICE_IDS):
                delay = 0
                if device == "HAND":
                    delay = {5: .021, 6: .006}.get(seq % 10, 0)
                events.append((seq / 60 + i * .001 + delay, i, seq))
        for arrival, i, seq in sorted(events):
            b.add(packet(DEVICE_IDS[i], seq + i * 600, 60), arrival)
        result = b.snapshot(3.005, "now")
        self.assertEqual(len(result["model_input"]), 180)
        for seq, frame in enumerate(result["frames"], 1):
            self.assertEqual(frame["sequences"]["HAND"], seq + 1200)
        self.assertFalse(b.snapshot(3.1, "now")["model_input"])

    def test_60_hz_missing_packet_requires_new_window(self):
        b = WindowBuilder(60, 3)
        for seq in range(1, 181):
            if seq != 100:
                feed(b, seq, seq / 60, 60, .001)
        self.assertFalse(b.snapshot(3.004, "now")["model_input"])
        for seq in range(181, 282):
            feed(b, seq, seq / 60, 60, .001)
        self.assertEqual(len(b.snapshot(4.69, "now")["model_input"]), 180)

    def test_alignment_drift_and_explicit_arrival_limit(self):
        for explicit in (False, True):
            b = WindowBuilder(60, 3, skew_ms=10 if explicit else None)
            for seq in range(1, 11):
                for i, device in enumerate(DEVICE_IDS):
                    p = packet(device, seq, 60)
                    delay = 0
                    if device == DEVICE_IDS[-1]:
                        if explicit and seq == 10:
                            delay = .011
                        elif not explicit:
                            p["timestamp_ms"] += 2 * seq
                    b.add(p, seq / 60 + i * .001 + delay)
            self.assertLess(len(b.frames), 10)
            self.assertIn("timing spread", b.last_reset)

    def test_hand_packet_25_arrives_after_26(self):
        b = WindowBuilder(60, 3)
        events = sorted((seq / 60 + i * .0005 + (.020 if i == 2 and seq == 25 else 0), i, seq)
                        for seq in range(1, 181) for i in range(4))
        for t, i, seq in events:
            b.add(packet(DEVICE_IDS[i], seq, 60), t)
            if i == 3 and seq in (24, 34):
                self.assertEqual(len(b.frames), seq)
        result = b.snapshot(3.003, "now")
        self.assertEqual(result["reordered_packets"], 1)
        self.assertEqual(len(result["model_input"]), 180)
        for seq, frame in enumerate(result["frames"], 1):
            self.assertEqual(set(frame["sequences"].values()), {seq})

    def test_missing_packet_blocks_complete_and_times_out(self):
        b = WindowBuilder(60, 3)
        for seq in range(1, 181):
            feed(b, seq, seq / 60, 60, .0005)
        b.add(packet("HAND", 182, 60), 3.034)
        self.assertFalse(b.snapshot(3.035, "now")["model_input"])
        self.assertEqual(b.snapshot(3.1, "now")["available_frames"], 0)
        self.assertFalse(b.held)

    def test_invalid_packet(self):
        p = packet(DEVICE_IDS[0], 1)
        self.assertTrue(valid_packet(p))
        p["acc_x"] = float("nan")
        self.assertFalse(valid_packet(p))
        self.assertFalse(valid_packet({"device_id": "UNKNOWN"}))


if __name__ == "__main__":
    unittest.main()
