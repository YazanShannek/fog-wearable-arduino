# fog-wearable-arduino
AI-Based Freezing of Gait Prediction System — Firmware, Laptop Receiver and Offline LSTM Research

Four XIAO ESP32-S3 + MPU6050 sketches for supervised bench data collection.

## Setup
- Install ESP32 board support, Adafruit MPU6050, Adafruit Unified Sensor and Adafruit BusIO in Arduino IDE.
- Verify wiring and actuator driver behavior for EACH device with a qualified lab supervisor before power-up. The HAND test used SDA D9, SCL D10, buzzer D8, motor D6; the other sketches assume this same wiring, which is not yet verified. Outputs are initialized LOW but this does not guarantee safe behavior at reset or with a wiring fault. Disconnect power if unexpected vibration persists.
- In each device folder, copy secrets.example.h to secrets.h if it does not already exist. Keep the existing Wi-Fi credentials private; do not replace them when updating. Add LAPTOP_IP and CAPSTONE_SAMPLE_RATE from the new example to existing secrets.h files. Check the laptop's current Wi-Fi IPv4 address with ipconfig; the fallback destination is 172.20.10.2.
- All four sketches must have the same rate setting: 1 Hz (connection test only), 50 Hz or 60 Hz (default experimental acquisition). Set the receiver's --rate to match. Override pin definitions locally only after verifying wiring.
- Select XIAO_ESP32S3 and the correct COM port. Verify and upload one sketch per device; open Serial Monitor at 115200 baud.
- Use a 2.4 GHz network that allows devices to communicate with one another. Start the laptop receiver on UDP port 5005. Test individually before running all four.
- If Wi-Fi fails, inspect [SCAN], Wi-Fi status and last disconnect reason. A local UDP send success does not establish reception at the laptop.

## Devices
| Sketch | Device ID |
|---|---|
| firmware/left_leg/left_leg.ino | LEFT_LEG |
| firmware/right_leg/right_leg.ino | RIGHT_LEG |
| firmware/hand/hand.ino | HAND |
| firmware/lower_back/lower_back.ino | LOWER_BACK |

## Protocol
JSON UDP fields: device_id, timestamp_ms (local uptime), sequence, sample_rate_hz, acc_x, acc_y, acc_z, gyro_x, gyro_y, gyro_z. Acceleration m/s²; gyroscope rad/s. UDP local port 5006, destination 5005. Actual sampling rate, packet loss and inter-device timing must be measured. Serial status and example readings are displayed approximately once per second.

Laptop software is included in this repository at the root. See below.

No model inference or warning activation is implemented in the firmware. These sketches are not compiled or verified on the physical devices here. The 1 Hz mode is not suitable for gait classification. No clinical use without appropriate verification and approvals.

References:
- https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/
- https://docs.espressif.com/projects/arduino-esp32/en/latest/api/wifi.html
- https://github.com/adafruit/Adafruit_MPU6050

## Laptop quick start (Windows / VS Code)
Download this repository's main branch and open its root in VS Code. Python 3.9+ is sufficient for the receiver; it uses only the standard library. If the four devices are already flashed with compatible firmware, keep their existing configuration and do not reflash just to run the receiver. Confirm their destination IP and rate match this laptop.

Run one of the following, matching the already-flashed device rate:

```powershell
python receiver.py --rate 1
```

```powershell
python receiver.py --rate 50 --window-seconds 3
```

Collect non-patient bench data from all four devices. Copy data/ai_window.json while the receiver is running and its status is complete_bench_window; Ctrl+C invalidates that window. The raw and combined CSVs persist. Do not disable the firewall. Keep all recorded data local.

## Offline ML
See [ml/README.md](ml/README.md) for dataset schema verification, dependencies and training. The original FoG-STAR data is not included; put your authorized local copy in data/sensor_data.csv. The LSTM source is an untrained research baseline. Receiver startup does not train or run the model and does not call ChatGPT API. No clinical use or automatic warning activation is supported.

## Receiver details
Four-device sensor receiver and model-independent experimental data export. Python 3.9+; standard library only.

## Run
1. Download/clone this repo and open in VS Code. Keep the original FoG-STAR sensor_data.csv unchanged and local.
2. If not already flashed with compatible firmware, flash the four sketches in firmware/ after verifying each device's wiring and safety. Put laptop IPv4, Wi-Fi credentials and sample rate in each local secrets.h.
3. On a trusted local Wi-Fi network, allow incoming UDP 5005 for the receiver if needed. Do not disable the firewall.
4. Run `python receiver.py --rate 1` for the initial one-reading-per-second bench test. Test each device then all four. Check ONLINE, packet counters, rate mismatch, and combined frame count.
5. For 60 Hz, set all four firmware configurations to 60 Hz and reflash, then run `python receiver.py --rate 60 --window-seconds 3`. Verify actual timing before model use.
6. Stop with Ctrl+C.

## Outputs (created automatically)
- data/live_sensor_data.csv: raw validated packets, original schema preserved. Old firmware or mismatched-rate packets are kept here only.
- data/combined_sensor_data.csv: 24 features per approximate arrival-time group, with session ID, rate, sequence numbers and timing metadata.
- data/ai_window.json: latest experimental window and status. A complete window contains feature_order and model_input of shape (rate * window_seconds, 24); no model-specific normalization or labels.
- All data files stay local and are ignored by Git.

## Model interface
Order is LEFT_LEG, RIGHT_LEG, HAND, LOWER_BACK, each with acc_x, acc_y, acc_z, gyro_x, gyro_y, gyro_z. Units m/s² and rad/s.
Use the exported window only if status is complete_bench_window, all devices are online, generated_at is fresh, and the rate matches the planned experiment. The file is invalidated on graceful shutdown; a forced termination can leave an old file, so always check timestamp and session.
At 60 Hz the first group must arrive within one sample period (16.67 ms). The receiver then checks each device's elapsed sample time relative to that first group, retaining the initial arrival offsets and the same 16.67 ms alignment limit. This accommodates short UDP bursts while retaining the 41.67 ms freshness bound. The initial offsets include network delay and can drift. The raw arrival spread remains in the CSV. Explicit `--max-skew-ms` or 1/50 Hz uses strict arrival grouping throughout.

At default 60 Hz, if a packet arrives one position early, the receiver holds one successor per device within the freshness budget. A pending gap blocks export. A further successor confirms a gap and starts a new run. Check `Reordered` for recovered pairs and `awaiting_sequence` in the JSON for pending devices. The display refreshes once per second, so a reset and seven new frames may look like a direct drop to seven.

Confirmed sequence gaps, restarts, invalid sample intervals and stale groups still interrupt a window. No samples are invented. Check `Best` for the session high and `Last reset` for the most recent interruption. An unmatched device identifies the discarded queue head, which may be waiting on a different device. Only the current complete window is usable for bench testing.

This is not evidence of actual measurement synchronization. Real-time clock alignment, sensor orientation/units, verified sampling, and model-specific preprocessing are still required.
The 1 Hz mode is ONLY for connection tests. Even 60 Hz must be validated against the dataset and model before any FoG prediction. No external API calls or patient warnings are implemented; do not send identifiable or patient data without appropriate authorization.

## Checks
Run `python -m unittest discover -v` for synthetic grouping tests. These do not validate network or clinical performance.

References:
- https://docs.python.org/3/library/socket.html
- https://docs.python.org/3/library/csv.html

## 60 Hz acquisition upgrade
- Set `#define CAPSTONE_SAMPLE_RATE 60` in EACH device's existing local secrets.h (the template defaults to 60, but existing overrides do not change). Keep private SSID/password, IP and verified wiring. Reflash all four sketches.
- Run `python receiver.py --rate 60 --window-seconds 3`. Target: about 60 received packets/s per device, 240 total, 180 x 24 complete bench window. Watch Serial acquired/missed/sent/failed counters; actual rates depend on hardware and network. A complete arrival-grouped window does not prove sensor clock alignment. Do not force completeness by increasing tolerance or inventing data. Investigate LOWER_BACK separately if missing.
- The microsecond scheduler skips missed slots instead of sending fake catch-up samples. MPU6050 internal update rate is configured to 200 Hz with the existing 21 Hz low-pass filter; host acquisition is nominal 60 Hz. Existing data CSV formats and actuator behavior are unchanged.
- Software checks: `python -m unittest discover -v`; `python tests/udp_smoke.py`; CI also compiles all four sketches. The LSTM is still untrained; physical testing, synchronization and clinical validation remain necessary.
