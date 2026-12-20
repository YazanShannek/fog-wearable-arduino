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
        self.best = 0
        self.held = {}
        self.reordered = 0
        self.last_reset = None
        # Explicit arrival limits and legacy rates retain strict grouping.
        self.track_clock = rate == 60 and skew_ms is None
        self.anchor = None

    def _clear_frames(self, reason):
        self.frames.clear()
        self.last_frame = None
        self.anchor = None
        self.last_reset = reason

    def reset(self, reason="reset"):
        self.held.clear()
        for queue in self.pending.values():
            queue.clear()
        self._clear_frames(reason)

    def add(self, packet, arrival):
        device = packet["device_id"]
        prev = self.last_packet.get(device)
        if self.track_clock and prev is not None:
            seq = packet["sequence"]
            # Hold at most one successor per device within the existing
            # freshness budget. Never fill a hole with a synthetic reading.
            if (seq == prev[0] + 2 and packet["timestamp_ms"] > prev[1]
                    and arrival - self.last_seen.get(device, float("-inf")) <= self.max_age):
                self.held.setdefault(device, (packet, arrival))
                return []
            if device in self.held and seq > prev[0] + 2:
                # A further successor confirms the gap. Start again with
                # the real buffered packets, including simultaneous gaps.
                buffered = sorted(self.held.values(), key=lambda item: item[1])
                self.reset(f"{device}: sequence gap")
                frames = []
                for successor, received in buffered:
                    if arrival - received > self.max_age:
                        continue
                    self.last_packet.pop(successor["device_id"], None)
                    frames.extend(self._accept(successor, received, arrival))
                frames.extend(self._accept(packet, arrival, arrival))
                return frames
            if device in self.held and seq == prev[0] + 1:
                successor, received = self.held.pop(device)
                if arrival - self.last_seen[device] > self.max_age:
                    self.reset(f"{device}: late sequence")
                else:
                    self.reordered += 1
                frames = self._accept(packet, arrival, arrival)
                frames.extend(self._accept(successor, received, arrival))
                return frames
        return self._accept(packet, arrival, arrival)

    def _accept(self, packet, arrival, now):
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
                self.reset(f"{device}: sequence or clock moved backwards")
            elif seq != prev_seq + 1 or (self.rate > 1 and not
                    0.5 * 1000 / self.rate <= stamp - prev_stamp <= 1.5 * 1000 / self.rate):
                # A contiguous sequence alone cannot prove the sensor sampled on time.
                self.reset(f"{device}: sequence gap" if seq != prev_seq + 1
                           else f"{device}: sample interval")
        self.last_packet[device] = (seq, stamp)
        self.last_seen[device] = max(arrival, self.last_seen.get(device, arrival))
        queue = self.pending[device]
        if len(queue) == queue.maxlen:
            self.dropped += 1
            self._clear_frames(f"{device}: queue full")
        queue.append((arrival, packet))
        result = []
        while all(self.pending[d] for d in DEVICE_IDS):
            heads = {d: self.pending[d][0] for d in DEVICE_IDS}
            lo = min(t for t, p in heads.values())
            hi = max(t for t, p in heads.values())
            # Establish phase from a tightly grouped first frame. Then compare
            # elapsed device times, never absolute uptimes across devices.
            times = {d: heads[d][0] for d in DEVICE_IDS}
            if self.anchor is not None:
                times = {d: self.anchor[d] + heads[d][1]["timestamp_ms"] / 1000
                         for d in DEVICE_IDS}
            stale = now - lo > self.max_age
            if stale or max(times.values()) - min(times.values()) > self.max_skew:
                oldest = min(heads, key=lambda d: heads[d][0]) if stale else min(times, key=times.get)
                self.pending[oldest].popleft()
                self.dropped += 1
                reason = "stale" if stale else "timing spread"
                self._clear_frames(f"{oldest}: unmatched ({reason})")
                continue
            ready = now
            if self.last_frame is not None:
                last = self.last_frame
                if (ready - last["arrival_monotonic_s"] > self.max_age
                        or any(heads[d][1]["sequence"] != last["sequences"][d] + 1
                               for d in DEVICE_IDS)):
                    self._clear_frames("frame discontinuity")
                    continue  # Recheck raw arrival spread before anchoring again.
            for d in DEVICE_IDS:
                self.pending[d].popleft()
            samples = {d: heads[d][1] for d in DEVICE_IDS}
            sequences = {d: samples[d]["sequence"] for d in DEVICE_IDS}
            if self.track_clock and self.anchor is None:
                self.anchor = {d: heads[d][0] - samples[d]["timestamp_ms"] / 1000
                               for d in DEVICE_IDS}
            frame = {
                "received_at": max((samples[d]["received_at"] for d in DEVICE_IDS)),
                "arrival_monotonic_s": ready,
                "arrival_skew_ms": round((hi - lo) * 1000, 3),
                "sequences": sequences,
                "device_timestamp_ms": {d: samples[d]["timestamp_ms"] for d in DEVICE_IDS},
                "device_received_at": {d: samples[d]["received_at"] for d in DEVICE_IDS},
                "values": [samples[d][field] for d in DEVICE_IDS for field in SENSOR_FIELDS],
            }
            self.frames.append(frame)
            self.best = max(self.best, len(self.frames))
            self.last_frame = frame
            result.append(frame)
        return result

    def snapshot(self, now, generated_at):
        online = {d: d in self.last_seen and now - self.last_seen[d] <= self.max_age
                  for d in DEVICE_IDS}
        fresh = (all(online.values()) and self.last_frame is not None
                 and now - self.last_frame["arrival_monotonic_s"] <= self.max_age)
        if not fresh and self.last_frame is not None:
            self.reset("stale devices or frame")
        complete = fresh and not self.held and len(self.frames) == self.size
        return {
            "schema_version": 1,
            "generated_at": generated_at,
            "status": "complete_bench_window" if complete else "waiting_for_complete_window",
            "clinical_validated": False,
            "alignment": ("arrival_anchored_device_elapsed" if self.track_clock
                          else "approximate_host_arrival_only"),
            "best_frames": self.best,
            "reordered_packets": self.reordered,
            "awaiting_sequence": sorted(self.held),
            "last_reset": self.last_reset,
            "nominal_sample_rate_hz": self.rate,
            "expected_frames": self.size,
            "available_frames": len(self.frames),
            "max_arrival_skew_ms": round((self.max_age if self.track_clock else self.max_skew) * 1000, 3),
            "max_alignment_skew_ms": round(self.max_skew * 1000, 3),
            "device_online": online,
            "dropped_unmatched": self.dropped,
            "feature_order": FEATURE_NAMES,
            "units": {"acc": "m/s^2", "gyro": "rad/s"},
            "frames": list(self.frames) if complete else [],
            "model_input": [f["values"] for f in self.frames] if complete else [],
        }
