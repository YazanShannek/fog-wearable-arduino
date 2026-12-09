#include <WiFi.h>
#include <WiFiUdp.h>
#include <Wire.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include "secrets.h"

// Pin assignments from the team's previously working HAND hardware test.
#define SDA_PIN D9
#define SCL_PIN D10
#define BUZZER_PIN D8
#define MOTOR_PIN D6

const char* DEVICE_ID = "HAND";
IPAddress laptopIP(192, 168, 8, 53);
const int laptopPort = 5005;
WiFiUDP udp;
Adafruit_MPU6050 mpu;
const int SAMPLE_RATE = 50;
const unsigned long SAMPLE_INTERVAL = 1000 / SAMPLE_RATE;
unsigned long lastSample = 0;
unsigned long sequenceNumber = 0;
unsigned long lastReconnect = 0;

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
  Serial.println("MPU6050 initialized.");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.println("Connecting to Wi-Fi...");
  udp.begin(5006);
}

void loop() {
  unsigned long currentTime = millis();
  if (WiFi.status() != WL_CONNECTED && currentTime - lastReconnect >= 5000) {
    lastReconnect = currentTime;
    WiFi.reconnect();
  }
  if (currentTime - lastSample >= SAMPLE_INTERVAL) {
    lastSample = currentTime;
    sensors_event_t a, g, temp;
    mpu.getEvent(&a, &g, &temp);
    sequenceNumber++;
    char packet[350];
    int n = snprintf(packet, sizeof(packet),
      "{\"device_id\":\"%s\","
      "\"timestamp_ms\":%lu,"
      "\"sequence\":%lu,"
      "\"acc_x\":%.4f,"
      "\"acc_y\":%.4f,"
      "\"acc_z\":%.4f,"
      "\"gyro_x\":%.4f,"
      "\"gyro_y\":%.4f,"
      "\"gyro_z\":%.4f}",
      DEVICE_ID, currentTime, sequenceNumber,
      a.acceleration.x, a.acceleration.y, a.acceleration.z,
      g.gyro.x, g.gyro.y, g.gyro.z);
    if (n < 0 || n >= (int)sizeof(packet)) return;
    if (WiFi.status() == WL_CONNECTED) {
      udp.beginPacket(laptopIP, laptopPort);
      udp.print(packet);
      udp.endPacket();
    }
    Serial.println(packet);
  }
}
