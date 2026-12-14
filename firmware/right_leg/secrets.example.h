#pragma once
#define WIFI_SSID "YOUR_WIFI_NAME"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

// Local laptop IPv4 address from ipconfig (comma-separated).
#define LAPTOP_IP 172, 20, 10, 2

// 1 Hz: bench connection test. 50/60 Hz: experimental collection only.
#define CAPSTONE_SAMPLE_RATE 60

// Verify the wiring of this individual device before using the sketch.
// Override the assumed HAND pin map here if needed.
// #define SDA_PIN D9
// #define SCL_PIN D10
// #define BUZZER_PIN D8
// #define MOTOR_PIN D6
