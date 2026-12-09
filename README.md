# fog-wearable-arduino
AI-Based Freezing of Gait Prediction System — Arduino Firmware

This capstone repository covers the initial sensor acquisition and UDP transmission phase only. It does not implement an LSTM, clock synchronization, buzzer or vibration control.

## Hardware and software
- Seeed Studio XIAO ESP32-S3, MPU6050 (GY-521), Arduino IDE.
- ESP32 board package by Espressif Systems; Adafruit MPU6050, Adafruit Unified Sensor, Adafruit BusIO.
- Default I2C pins and default MPU6050 address are assumed; use the wiring from the previously successful sensor test.

## Sketches
| Sketch | Device ID |
|---|---|
| firmware/left_leg/left_leg.ino | LEFT_LEG |
| firmware/right_leg/right_leg.ino | RIGHT_LEG |
| firmware/hand/hand.ino | HAND |
| firmware/lower_back/lower_back.ino | LOWER_BACK |

## Setup
1. In each sketch folder, copy `secrets.example.h` to `secrets.h` and enter your local Wi-Fi SSID and password. Never commit `secrets.h`.
2. Open the corresponding `.ino` file in Arduino IDE and select XIAO_ESP32S3 and the correct port.
3. Confirm the laptop's IPv4 address. The current destination is `192.168.8.53`; update `laptopIP` in each sketch if it changes.
4. Start the existing Python UDP receiver on port 5005. Ensure the laptop and devices are on the same network; ESP32-S3 uses 2.4 GHz Wi-Fi.
5. Upload and bench-test each device individually, then test all four together. Use Serial Monitor at 115200 baud.

## Protocol
UDP JSON, destination port 5005, local UDP port 5006, nominal sampling frequency 50 Hz/device.
Fields: device_id, timestamp_ms, sequence, acc_x, acc_y, acc_z, gyro_x, gyro_y, gyro_z.
Acceleration is in m/s²; angular velocity is in rad/s. Device timestamps are uptime in milliseconds, not a shared clock. Sequence numbers may restart on reboot. UDP delivery is not guaranteed.

## Verification and limitations
Firmware is a draft based on the previously provided Arduino code; it has not been compiled or tested in this environment or on the physical devices. Verify actual sample frequency, packet loss, timestamp synchronization, sensor units, and dataset compatibility before model integration. Keep the original FoG-STAR dataset separate from collected live CSV data. No Wi-Fi credentials or patient data are included. Bench prototype only; not clinically validated or intended for patient use.

## References
- https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/
- https://docs.espressif.com/projects/arduino-esp32/en/latest/api/wifi.html
- https://github.com/adafruit/Adafruit_MPU6050
