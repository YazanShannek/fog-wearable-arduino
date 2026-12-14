"""Local synthetic UDP smoke test, not a hardware or clinical test."""
import csv
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import DEVICE_IDS, SENSOR_FIELDS, UDP_PORT


def main():
    with tempfile.TemporaryDirectory() as folder:
        dest = Path(folder)
        for file in ("receiver.py", "config.py", "window_builder.py"):
            shutil.copy(ROOT / file, dest / file)
        proc = subprocess.Popen([sys.executable, "-u", "receiver.py", "--rate", "60"],
                                cwd=dest, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True)
        try:
            deadline = time.monotonic() + 5
            path = dest / "data" / "ai_window.json"
            while not path.exists() and time.monotonic() < deadline and proc.poll() is None:
                time.sleep(.02)
            assert path.exists(), "receiver did not start"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                start = time.monotonic()
                # CI scheduling jitter may interrupt a window. Allow recovery for up
                # to 20 seconds, retaining the same strict 180-frame requirement.
                for seq in range(1, 1201):
                    target = start + seq / 60
                    while time.monotonic() < target:
                        time.sleep(min(.001, max(0, target - time.monotonic())))
                    for d in DEVICE_IDS:
                        p = dict(device_id=d, sequence=seq, timestamp_ms=round(seq * 1000 / 60),
                                 sample_rate_hz=60)
                        p.update(dict.fromkeys(SENSOR_FIELDS, 1.0))
                        sock.sendto(json.dumps(p).encode(), ("127.0.0.1", UDP_PORT))
                    if seq > 190:
                        window = json.loads(path.read_text())
                        if window["status"] == "complete_bench_window":
                            assert len(window["model_input"]) == 180
                            assert all(len(row) == 24 for row in window["model_input"])
                            assert window["invalid_packets"] == window["incompatible_rate_packets"] == 0
                            break
                else:
                    raise AssertionError("No complete 60 Hz window in 20 seconds of synthetic loopback")
            with (dest / "data" / "combined_sensor_data.csv").open() as f:
                assert sum(1 for _ in csv.DictReader(f)) >= 180
            with (dest / "data" / "live_sensor_data.csv").open() as f:
                assert sum(1 for _ in csv.DictReader(f)) >= 720
            print("60 Hz synthetic UDP: 180 x 24 complete window, raw and combined CSV verified")
        finally:
            if proc.poll() is None:
                if os.name == "posix":
                    proc.send_signal(signal.SIGINT)
                else:
                    proc.terminate()
            try:
                print(proc.communicate(timeout=5)[0])
            except subprocess.TimeoutExpired:
                proc.kill()
                print(proc.communicate()[0])


if __name__ == "__main__":
    main()
