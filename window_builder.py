"""Arrival-time grouping for experimental bench data, NOT clock synchronization."""
from collections import deque
from config import DEVICE_IDS, SENSOR_FIELDS, FEATURE_NAMES


class WindowBuilder:
    def __init__(self, rate=1, seconds=3, skew_ms=None):
        self.rate = rate
        self.size = rate * seconds
        self.max_skew = (1000 / rate if skew_ms is None else skew_ms) / 1000
        self.max_age = 2.5 / rate
        self.pending = {device: deque(maxlen=max(4, rate * 2)) for device in DEVICE_IDS}
        self.last_seen = {}
        self.last_packet = {}
        self.frames = deque(maxlen=self.size)
        self.last_frame = None
        self.dropped = 0

    def reset(self):
        for queue in self.pending.values():
            queue.clear()
        self.frames.clear()
        self.last_frame = None

    def add(self, packet, arrival):
        device = packet["device_id"]
        seq = packet["sequence"]
        stamp = packet["timestamp_ms"]
        prev = self.last_packet.get(device)
        if prev is not None:
            prev_seq, prev_stamp = prev
            if seq == prev_seq and stamp == prev_stamp:
                return []
            if seq < prev_seq and stamp >= prev_stamp:
                return []
            if seq <= prev_seq or stamp < prev_stamp:
                # Possible reboot or delayed old packet: conservatively reset.
                self.reset()
            elif seq != prev_seq + 1 or (self.rate > 1 and not
                    0.5 * 1000 / self.rate <= stamp - prev_stamp <= 1.5 * 1000 / self.rate):
                # A contiguous sequence alone cannot prove the sensor sampled on time.
                self.reset()
        self.last_packet[device] = (seq, stamp)
        self.last_seen[device] = arrival
        queue = self.pending[device]
        if len(queue) == queue.maxlen:
            self.dropped += 1
            self.frames.clear()
            self.last_frame = None
        queue.append((arrival, packet))
        result = []
        while all(self.pending[d] for d in DEVICE_IDS):
            heads = {d: self.pending[d][0] for d in DEVICE_IDS}
            lo = min(t for t, p in heads.values())
            hi = max(t for t, p in heads.values())
            if hi - lo > self.max_skew or arrival - lo > self.max_age:
                oldest = min(heads, key=lambda d: heads[d][0])
                self.pending[oldest].popleft()
                self.dropped += 1
                self.frames.clear()
                self.last_frame = None
                continue
            for d in DEVICE_IDS:
                self.pending[d].popleft()
            samples = {d: heads[d][1] for d in DEVICE_IDS}
            sequences = {d: samples[d]["sequence"] for d in DEVICE_IDS}
            if self.last_frame is not None:
                last = self.last_frame
                if (hi - last["arrival_monotonic_s"] > self.max_age
                    or any(sequences[d] != last["sequences"][d] + 1 for d in DEVICE_IDS)):
                    self.frames.clear()
            frame = {
                "received_at": max((samples[d]["received_at"] for d in DEVICE_IDS)),
                "arrival_monotonic_s": hi,
                "arrival_skew_ms": round((hi - lo) * 1000, 3),
                "sequences": sequences,
                "device_timestamp_ms": {d: samples[d]["timestamp_ms"] for d in DEVICE_IDS},
                "device_received_at": {d: samples[d]["received_at"] for d in DEVICE_IDS},
                "values": [samples[d][field] for d in DEVICE_IDS for field in SENSOR_FIELDS],
            }
            self.frames.append(frame)
            self.last_frame = frame
            result.append(frame)
        return result

    def snapshot(self, now, generated_at):
        online = {d: d in self.last_seen and now - self.last_seen[d] <= self.max_age
                  for d in DEVICE_IDS}
        fresh = (all(online.values()) and self.last_frame is not None
                 and now - self.last_frame["arrival_monotonic_s"] <= self.max_age)
        if not fresh and self.last_frame is not None:
            self.reset()
        complete = fresh and len(self.frames) == self.size
        return {
            "schema_version": 1,
            "generated_at": generated_at,
            "status": "complete_bench_window" if complete else "waiting_for_complete_window",
            "clinical_validated": False,
            "alignment": "approximate_host_arrival_only",
            "nominal_sample_rate_hz": self.rate,
            "expected_frames": self.size,
            "available_frames": len(self.frames),
            "max_arrival_skew_ms": round(self.max_skew * 1000, 3),
            "device_online": online,
            "dropped_unmatched": self.dropped,
            "feature_order": FEATURE_NAMES,
            "units": {"acc": "m/s^2", "gyro": "rad/s"},
            "frames": list(self.frames) if complete else [],
            "model_input": [f["values"] for f in self.frames] if complete else [],
        }
