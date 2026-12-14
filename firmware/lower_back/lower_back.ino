#include <WiFi.h>
#include <atomic>
#include <esp_timer.h>
#include "sample_clock.h"
#include <WiFiUdp.h>
#include <Wire.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include "secrets.h"

// Assumed common pin map, based on the HAND hardware test.
// Verify the actual wiring and active-low/off behavior on EACH device before power-up.
// Local overrides can be defined in the ignored secrets.h.
#ifndef SDA_PIN
#define SDA_PIN D9
#endif
#ifndef SCL_PIN
#define SCL_PIN D10
#endif
#ifndef BUZZER_PIN
#define BUZZER_PIN D8
#endif
#ifndef MOTOR_PIN
#define MOTOR_PIN D6
#endif
#ifndef LAPTOP_IP
#define LAPTOP_IP 172, 20, 10, 2
#endif
#ifndef CAPSTONE_SAMPLE_RATE
#define CAPSTONE_SAMPLE_RATE 60
#endif
static_assert(CAPSTONE_SAMPLE_RATE == 1 || CAPSTONE_SAMPLE_RATE == 50 || CAPSTONE_SAMPLE_RATE == 60,
              "Select 1 Hz bench test, 50 Hz or 60 Hz experimental collection");

const char* DEVICE_ID = "LOWER_BACK";
IPAddress laptopIP(LAPTOP_IP);
const int laptopPort = 5005;
WiFiUDP udp;
Adafruit_MPU6050 mpu;
// Nominal acquisition rate; actual timing and losses must be measured.
const int SAMPLE_RATE = CAPSTONE_SAMPLE_RATE;
SampleClock sampleClock(SAMPLE_RATE);
uint64_t missedSlots = 0;
unsigned long acquired = 0;
unsigned long sequenceNumber = 0;
unsigned long lastReport = 0;
unsigned long udpSent = 0;
unsigned long udpFailed = 0;
bool udpReady = false;
std::atomic<int> lastDisconnectReason{0};
unsigned long lastConnectAttempt = 0;

void onWiFiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    lastDisconnectReason.store(info.wifi_sta_disconnected.reason);
  } else if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP) {
    lastDisconnectReason.store(0);
  }
}

void scanTargetNetwork() {
  Serial.println("[SCAN] Searching for configured Wi-Fi network...");
  int count = WiFi.scanNetworks(false, true);
  bool found = false;
  for (int i = 0; i < count; i++) {
    if (WiFi.SSID(i) == WIFI_SSID) {
      found = true;
      Serial.print("[SCAN] Target FOUND | Channel: ");
      Serial.print(WiFi.channel(i));
      Serial.print(" | RSSI: ");
      Serial.println(WiFi.RSSI(i));
    }
  }
  if (count < 0) Serial.println("[SCAN] Scan failed");
  else if (!found) Serial.println("[SCAN] Target NOT FOUND; check SSID and 2.4 GHz hotspot");
  WiFi.scanDelete();
}

void reportStatus() {
  wl_status_t status = WiFi.status();
  Serial.print("[WiFi] ");
  if (status == WL_CONNECTED) {
    Serial.print("CONNECTED | ESP32 IP: ");
    Serial.print(WiFi.localIP());
    Serial.print(" | Destination: ");
    Serial.print(laptopIP);
    Serial.print(":");
    Serial.print(laptopPort);
    Serial.print(" | RSSI: ");
    Serial.println(WiFi.RSSI());
  } else {
    Serial.print("NOT CONNECTED | status: ");
    Serial.println((int)status);
    Serial.print("[WiFi] Last disconnect reason: ");
    Serial.println(lastDisconnectReason.load());
    if (status == WL_NO_SSID_AVAIL) Serial.println("[WiFi] Network not found");
    if (status == WL_CONNECT_FAILED) Serial.println("[WiFi] Connection failed; check hotspot settings");
  }
  Serial.print("[UDP] Local send successes: ");
  Serial.print(udpSent);
  Serial.print(" | Local send failures: ");
  Serial.println(udpFailed);
}

void setup() {
  // Collection-only firmware: keep both warning outputs inactive.
  // The team's previous test uses LOW to stop the motor.
  pinMode(MOTOR_PIN, OUTPUT);
  digitalWrite(MOTOR_PIN, LOW);
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(BUZZER_PIN, LOW);

  Serial.begin(115200);
  Wire.begin(SDA_PIN, SCL_PIN);
  delay(500);

  if (!mpu.begin(0x68, &Wire) && !mpu.begin(0x69, &Wire)) {
    Serial.println("MPU6050 not found!");
    while (true) { delay(100); }
  }
  mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
  mpu.setGyroRange(MPU6050_RANGE_500_DEG);
  mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
  // With DLPF enabled: 1 kHz / (1 + 4) = 200 Hz internal update rate.
  // Host-facing sampling remains 60 Hz (or the configured rate).
  mpu.setSampleRateDivisor(4);
  Serial.println("MPU6050 initialized.");
  WiFi.onEvent(onWiFiEvent);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  scanTargetNetwork();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastConnectAttempt = millis();
  Serial.println("Connecting to Wi-Fi...");
  sampleClock.start((uint64_t)esp_timer_get_time());
  Serial.printf("Nominal acquisition: %d Hz\n", SAMPLE_RATE);
}

void loop() {
  unsigned long currentTime = millis();
  if (WiFi.status() != WL_CONNECTED && currentTime - lastConnectAttempt >= 30000UL) {
    lastConnectAttempt = currentTime;
    Serial.println("[WiFi] Retrying connection...");
    WiFi.reconnect();
  }
  if (WiFi.status() == WL_CONNECTED) {
    if (!udpReady) udpReady = udp.begin(5006) == 1;
  } else if (udpReady) {
    udp.stop();
    udpReady = false;
  }
  const uint64_t sampleUs = (uint64_t)esp_timer_get_time();
  const uint64_t slots = sampleClock.due(sampleUs);
  if (slots) {
    missedSlots += slots - 1;
    sequenceNumber += (unsigned long)slots;
    sensors_event_t a, g, temp;
    if (!mpu.getEvent(&a, &g, &temp)) return;
    acquired++;
    char packet[350];
    int n = snprintf(packet, sizeof(packet),
      "{\"device_id\":\"%s\","
      "\"timestamp_ms\":%lu,"
      "\"sequence\":%lu,"
      "\"sample_rate_hz\":%d,"
      "\"acc_x\":%.4f,"
      "\"acc_y\":%.4f,"
      "\"acc_z\":%.4f,"
      "\"gyro_x\":%.4f,"
      "\"gyro_y\":%.4f,"
      "\"gyro_z\":%.4f}",
      DEVICE_ID, (unsigned long)(sampleUs / 1000ULL), sequenceNumber, SAMPLE_RATE,
      a.acceleration.x, a.acceleration.y, a.acceleration.z,
      g.gyro.x, g.gyro.y, g.gyro.z);
    if (n < 0 || n >= (int)sizeof(packet)) return;
    if (WiFi.status() == WL_CONNECTED && udpReady) {
      if (udp.beginPacket(laptopIP, laptopPort)) {
        udp.print(packet);
        if (udp.endPacket() == 1) udpSent++;
        else udpFailed++;
      } else {
        udpFailed++;
      }
    }
    if (SAMPLE_RATE == 1) Serial.println(packet);
  }
  if (currentTime - lastReport >= 1000) {
    lastReport = currentTime;
    if (SAMPLE_RATE == 1) reportStatus();
    else Serial.printf("[ACQ] %d Hz | acquired=%lu missed=%llu sent=%lu failed=%lu WiFi=%d\n",
                       SAMPLE_RATE, acquired, (unsigned long long)missedSlots,
                       udpSent, udpFailed, (int)WiFi.status());
  }
}
