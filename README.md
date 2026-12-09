# fog-wearable-arduino
AI-Based Freezing of Gait Prediction System — Arduino Firmware

Four XIAO ESP32-S3 + MPU6050 sketches for supervised bench data collection.

## Setup
- Install ESP32 board support, Adafruit MPU6050, Adafruit Unified Sensor and Adafruit BusIO in Arduino IDE.
- Verify wiring and actuator driver behavior for EACH device with a qualified lab supervisor before power-up. The HAND test used SDA D9, SCL D10, buzzer D8, motor D6; the other sketches assume this same wiring, which is not yet verified. Outputs are initialized LOW but this does not guarantee safe behavior at reset or with a wiring fault. Disconnect power if unexpected vibration persists.
- In each device folder, copy secrets.example.h to secrets.h if it does not already exist. Keep the existing Wi-Fi credentials private; do not replace them when updating. Add LAPTOP_IP and CAPSTONE_SAMPLE_RATE from the new example to existing secrets.h files. Check the laptop's current Wi-Fi IPv4 address with ipconfig; the fallback destination is 172.20.10.2.
- All four sketches must have the same rate setting: 1 Hz (default, connection test only) or 50 Hz (experimental acquisition). Set the receiver's --rate to match. Override pin definitions locally only after verifying wiring.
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

Laptop software: https://github.com/YazanShannek/CAPSTONE_RECEIVER

No model or warning activation is implemented. These sketches are not compiled or verified on the physical devices here. The 1 Hz mode is not suitable for gait classification. No clinical use without appropriate verification and approvals.

References:
- https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/
- https://docs.espressif.com/projects/arduino-esp32/en/latest/api/wifi.html
- https://github.com/adafruit/Adafruit_MPU6050
