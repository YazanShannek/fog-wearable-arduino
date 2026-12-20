"""Experimental partial-window inference. Never use these scores for alerts.

Run receiver.py --demo, then python bench_model.py PATH_TO_TRAINING_OUTPUT
in a second terminal with TensorFlow installed. Use only trusted, compatible
training artifacts with acceleration in m/s² and gyro in rad/s.
"""
import argparse
import json
import math
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from config import AI_WINDOW_FILE, DEVICE_IDS, FEATURE_NAMES, SENSOR_FIELDS


class DemoBuffer:
    """Independent buffers for a common three-second host-time grid."""
    def __init__(self, start):
        self.start = start
        self.buffers = {d: deque(maxlen=360) for d in DEVICE_IDS}

    def add(self, packet, arrival):
        buf = self.buffers[packet["device_id"]]
        if packet.get("sample_rate_hz") != 60:
            buf.clear()
            return
        if buf:
            prev = buf[-1][1]
            if packet["sequence"] <= prev["sequence"]:
                if prev["sequence"] - packet["sequence"] <= 2:
                    return
                buf.clear()
            elif packet["timestamp_ms"] <= prev["timestamp_ms"]:
                buf.clear()
        buf.append((arrival, packet))

    def snapshot(self, now):
        rows = [[None] * 24 for _ in range(180)]
        counts = {}
        good = []
        for i, (device, buf) in enumerate(self.buffers.items()):
            counts[device] = 0
            if not buf or now - buf[-1][0] > .15:
                continue
            # Estimate each clock offset from its least delayed recent sample.
            recent = [(t, p) for t, p in buf if now - t <= 3.1]
            offset = min(t - p["timestamp_ms"] / 1000 for t, p in recent)
            slots = {}
            for _, p in recent:
                age = now - (offset + p["timestamp_ms"] / 1000)
                slot = 179 - math.floor(age * 60 + 1e-7)
                if 0 <= slot < 180:
                    slots[slot] = p
            counts[device] = len(slots)
            # Demo policy only. Exclude sparse streams as a whole.
            if len(slots) >= 162 and max(slots) >= 171:
                good.append(device)
                for slot, p in slots.items():
                    rows[slot][6*i:6*i+6] = [p[f] for f in SENSOR_FIELDS]
        ready = now - self.start >= 3 and len(good) >= 3
        return dict(status="demo_ready" if ready else "demo_waiting",
                    clinical_validated=False, observed_slots=counts,
                    excluded=[d for d in DEVICE_IDS if d not in good],
                    missing_policy="training_mean", rows=rows if ready else [])


def predict(payload, model, meta, now):
    demo = payload.get("demo", {})
    if (payload["status"] == "receiver_stopped" or demo.get("status") != "demo_ready"
            or not 0 <= now - datetime.fromisoformat(payload["generated_at"]).timestamp() <= 2):
        return None
    import numpy as np
    rows = demo["rows"]
    if (payload["feature_order"] != FEATURE_NAMES or meta["feature_order"] != FEATURE_NAMES
            or meta["rate_hz"] != 60 or meta["window_steps"] != 180
            or payload["nominal_sample_rate_hz"] != 60):
        raise ValueError("Expected matching 60 Hz, 180-step training metadata and feature order")
    mean, scale = (np.asarray(meta[k], dtype=float) for k in ("mean", "scale"))
    if any(v.shape != (24,) or not np.isfinite(v).all() for v in (mean, scale)) or (scale <= 0).any():
        raise ValueError("Invalid training scaler")
    x = np.array([[0. if value is None else (value - mean[i]) / scale[i]
                   for i, value in enumerate(row)] for row in rows], dtype=np.float32)
    if x.shape != (180, 24) or not np.isfinite(x).all():
        raise ValueError("Invalid demo input")
    scores = model.predict(x[None], verbose=0)[0]
    return dict(zip(meta["classes"], map(float, scores)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    import tensorflow as tf
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    model = tf.keras.models.load_model(folder / "fog_lstm.keras", compile=False)
    print("DEMO ONLY. Missing channels use training means. No clinical use or alerts.")
    last = None
    while True:
        time.sleep(.2)
        try:
            payload = json.loads(AI_WINDOW_FILE.read_text(encoding="utf-8"))
        except (FileNotFoundError, PermissionError, json.JSONDecodeError):
            continue
        if payload["status"] == "receiver_stopped":
            return
        if payload["generated_at"] == last:
            continue
        last = payload["generated_at"]
        scores = predict(payload, model, meta, time.time())
        if scores is None:
            print("Waiting for fresh --demo data", flush=True)
        else:
            demo = payload["demo"]
            print("DEMO ONLY", last, "excluded", demo["excluded"],
                  "observed", demo["observed_slots"], "scores", scores, flush=True)


if __name__ == "__main__":
    main()
