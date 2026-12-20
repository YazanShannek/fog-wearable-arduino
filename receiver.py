import argparse
import csv
import json
import math
import socket
import tempfile
from pathlib import Path
import time
import uuid
from datetime import datetime, timezone
from config import (UDP_IP, UDP_PORT, BUFFER_SIZE, DEVICE_IDS, CSV_FILE, CSV_COLUMNS,
                    COMBINED_FILE, AI_WINDOW_FILE, SAMPLE_RATE, WINDOW_SECONDS,
                    SENSOR_FIELDS, FEATURE_NAMES, SUPPORTED_RATES)
from window_builder import WindowBuilder


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def valid_packet(data):
    if not isinstance(data, dict) or data.get("device_id") not in DEVICE_IDS:
        return False
    for key in ("timestamp_ms", "sequence"):
        value = data.get(key)
        if type(value) is not int or value < 0:
            return False
    if "sample_rate_hz" in data and (type(data["sample_rate_hz"]) is not int
                                    or data["sample_rate_hz"] not in SUPPORTED_RATES):
        return False
    for key in SENSOR_FIELDS:
        value = data.get(key)
        if type(value) not in (int, float) or not math.isfinite(value):
            return False
    return True


def prepare_csv(file, columns):
    file.seek(0)
    header = next(csv.reader(file), None)
    if header is not None and header != columns:
        raise ValueError("Existing CSV has incompatible columns; preserve it and choose a new output file.")
    file.seek(0, 2)
    writer = csv.DictWriter(file, fieldnames=columns)
    if file.tell() == 0:
        writer.writeheader()
        file.flush()
    return writer


def publish(payload):
    """Keep the previous complete JSON intact if Windows denies replacement."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                         dir=AI_WINDOW_FILE.parent, prefix="ai_window-",
                                         suffix=".tmp") as stream:
            tmp = Path(stream.name)
            stream.write(json.dumps(payload, allow_nan=False))
        # Keep retries shorter than a 60 Hz sampling period during capture.
        attempts = 8 if payload.get("status") == "receiver_stopped" else 3
        for attempt in range(attempts):
            try:
                tmp.replace(AI_WINDOW_FILE)
                tmp = None
                return True
            except PermissionError:
                if attempt == attempts - 1:
                    raise
                time.sleep(.004)
    except PermissionError as exc:
        print(f"Window export blocked ({exc}). JSON may be stale. "
              "Check file locks and data folder permissions.", flush=True)
        return False
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError as exc:
                print(f"Temporary window cleanup failed: {exc}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Four-device bench receiver")
    parser.add_argument("--rate", type=int, choices=SUPPORTED_RATES, default=SAMPLE_RATE)
    parser.add_argument("--window-seconds", type=int, choices=range(1, 31),
                        default=WINDOW_SECONDS)
    parser.add_argument("--max-skew-ms", type=float, default=None)
    parser.add_argument("--demo", action="store_true",
                        help="Export experimental partial data for bench_model.py (60 Hz, 3 s)")
    args = parser.parse_args()
    demo = None
    if args.demo:
        if (args.rate, args.window_seconds) != (60, 3):
            parser.error("--demo requires 60 Hz and three seconds")
        from bench_model import DemoBuffer
        demo = DemoBuffer(time.monotonic())
    if args.max_skew_ms is not None and not (0 < args.max_skew_ms <= 1000 / args.rate):
        parser.error("max skew must be positive and no greater than one sample interval")
    CSV_FILE.parent.mkdir(parents=True, exist_ok=True)
    builder = WindowBuilder(args.rate, args.window_seconds, args.max_skew_ms)
    counts = dict.fromkeys(DEVICE_IDS, 0)
    session_id = str(uuid.uuid4())
    invalid = mismatched = combined = 0
    owns_output = False
    last_display = time.monotonic()
    display_counts = counts.copy()
    observed_rates = dict.fromkeys(DEVICE_IDS, 0.0)
    columns = ["session_id", "received_at", "nominal_rate_hz", "arrival_skew_ms",
               "sequences", "device_timestamp_ms", "device_received_at"] + FEATURE_NAMES

    def status(now):
        payload = builder.snapshot(now, utc_now())
        payload.update(session_id=session_id, raw_packet_counts=counts.copy(),
                       invalid_packets=invalid, incompatible_rate_packets=mismatched,
                       combined_frames=combined, window_seconds=args.window_seconds,
                       received_packets_per_second=observed_rates.copy())
        if demo:
            payload["demo"] = demo.snapshot(now)
        return payload

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((UDP_IP, UDP_PORT))
            owns_output = True
            sock.settimeout(0.05)
            with CSV_FILE.open("a+", newline="", encoding="utf-8") as raw, \
                    COMBINED_FILE.open("a+", newline="", encoding="utf-8") as joined:
                raw_writer = prepare_csv(raw, CSV_COLUMNS)
                joined_writer = prepare_csv(joined, columns)
                publish(status(time.monotonic()))
                print(f"CAPSTONE RECEIVER | UDP {UDP_PORT} | {args.rate} Hz | "
                      f"{args.window_seconds}s window", flush=True)
                print("Waiting for all four devices...", flush=True)

                while True:
                    try:
                        packet, address = sock.recvfrom(BUFFER_SIZE)
                        arrival = time.monotonic()
                        received_at = utc_now()
                    except socket.timeout:
                        packet = None

                    if packet is not None:
                        try:
                            data = json.loads(packet.decode("utf-8"))
                            if not valid_packet(data):
                                raise ValueError("Invalid packet")
                        except (ValueError, TypeError, OverflowError, RecursionError):
                            invalid += 1
                        else:
                            data["received_at"] = received_at
                            raw_writer.writerow({key: data[key] for key in CSV_COLUMNS})
                            device = data["device_id"]
                            counts[device] += 1
                            if demo:
                                demo.add(data, arrival)
                            if data.get("sample_rate_hz") != args.rate:
                                # Old or mixed-rate packets remain in the raw CSV only.
                                mismatched += 1
                                builder.reset(f"{device}: rate mismatch")
                                builder.last_seen.pop(device, None)
                            else:
                                for frame in builder.add(data, arrival):
                                    row = {"session_id": session_id,
                                           "received_at": frame["received_at"],
                                           "nominal_rate_hz": args.rate,
                                           "arrival_skew_ms": frame["arrival_skew_ms"]}
                                    for key in ("sequences", "device_timestamp_ms", "device_received_at"):
                                        row[key] = json.dumps(frame[key])
                                    row.update(zip(FEATURE_NAMES, frame["values"]))
                                    joined_writer.writerow(row)
                                    combined += 1

                    now = time.monotonic()
                    if now - last_display >= 1.0:
                        elapsed = now - last_display
                        observed_rates.update({d: round((counts[d] - display_counts[d]) / elapsed, 2)
                                               for d in DEVICE_IDS})
                        display_counts = counts.copy()
                        raw.flush()
                        joined.flush()
                        payload = status(now)
                        if not publish(payload):
                            print("Recording continues. Retrying with the next snapshot.", flush=True)
                        online = " | ".join(f"{d}: {'ONLINE' if v else 'WAITING'}"
                                            for d, v in payload["device_online"].items())
                        print(online, flush=True)
                        print("Received packets/s:", observed_rates, flush=True)
                        print(f"Packets: {counts} | Invalid: {invalid} | Rate mismatch: {mismatched}", flush=True)
                        print(f"Combined: {combined} | Window: {payload['available_frames']}/"
                              f"{payload['expected_frames']} | {payload['status']}", flush=True)
                        print(f"Best: {payload['best_frames']} | Reordered: {payload['reordered_packets']} | Last reset: {payload['last_reset']}", flush=True)
                        if demo:
                            info = payload["demo"]
                            print("DEMO ONLY", info["status"], info["observed_slots"],
                                  "excluded", info["excluded"], flush=True)
                        if payload["model_input"]:
                            print("Latest 24 values:", payload["model_input"][-1], flush=True)
                        last_display = now

    except KeyboardInterrupt:
        print("\nReceiver stopped.")
    except (OSError, ValueError) as exc:
        print(f"Receiver error: {exc}")
        raise SystemExit(1) from exc
    finally:
        # Invalidate the exported window on graceful exit (also check generated_at when consuming).
        try:
            if owns_output:
                payload = status(time.monotonic())
                payload.pop("demo", None)
                payload.update(status="receiver_stopped", frames=[], model_input=[])
                publish(payload)
        except OSError as exc:
            print(f"Could not invalidate JSON: {exc}")
        print(f"Raw packets: {counts} | Combined frames: {combined}")
        print(f"Raw CSV: {CSV_FILE}\nCombined CSV: {COMBINED_FILE}\nWindow: {AI_WINDOW_FILE}")


if __name__ == "__main__":
    main()
