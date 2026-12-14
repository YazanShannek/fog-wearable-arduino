from pathlib import Path

# UDP network settings (listen on all local interfaces).
UDP_IP = "0.0.0.0"
UDP_PORT = 5005
BUFFER_SIZE = 4096

DEVICE_IDS = ["LEFT_LEG", "RIGHT_LEG", "HAND", "LOWER_BACK"]
SUPPORTED_RATES = (1, 50, 60)
SAMPLE_RATE = 60  # Default experimental acquisition; match all flashed devices.
WINDOW_SECONDS = 3
SENSOR_FIELDS = ("acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z")
FEATURE_NAMES = [f"{device}_{field}" for device in DEVICE_IDS for field in SENSOR_FIELDS]
DATA_DIR = Path(__file__).resolve().parent / "data"
COMBINED_FILE = DATA_DIR / "combined_sensor_data.csv"
AI_WINDOW_FILE = DATA_DIR / "ai_window.json"

# Keep live recordings separate from the original FoG-STAR dataset.
CSV_FILE = Path(__file__).resolve().parent / "data" / "live_sensor_data.csv"
CSV_COLUMNS = [
    "received_at", "device_id", "timestamp_ms", "sequence",
    "acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z"
]
