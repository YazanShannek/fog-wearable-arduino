# Offline FoG research baseline

Use Python 3.11 or 3.12 in a separate environment. This does not change receiver.py or firmware. The dataset is not included in the repo. Do not publish patient data, trained artifacts or participant IDs.

From repo root on Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r ml/requirements.txt
.\.venv\Scripts\python.exe ml/train_lstm.py inspect --csv data/sensor_data.csv
Copy-Item ml/schema.example.json data/schema.json
```

Confirm all 24 column names, sensor axis conventions, units, recording IDs, timestamp unit, actual rate and exact FoG annotation values from the original dataset documentation. Edit data/schema.json; unit_scale converts source values to m/s² and rad/s, and is 1 only if already in those units. Null values and placeholders are intentionally not valid. The example is not a verified FoG-STAR schema. Use only eligible recorded activities; if dataset includes nonwalking or unknown labels, review the evaluation scope and derive a separate eligible dataset preserving recording boundaries before training. The original CSV remains unchanged.

```powershell
.\.venv\Scripts\python.exe ml/train_lstm.py train --csv data/sensor_data.csv --schema data/schema.json --output data/lstm_run1 --epochs 20
```

Default 3-second causal windows, 0.25-second stride, 15-second future-label horizon; participant-disjoint train/validation/test; train-only standardization and class weights. Review validation results before opting into held-out test evaluation using --evaluate-test in a final run with a new output folder. This baseline reports window-level test metrics, not episode lead time or false alarms/hour. Add those before making performance claims. Training at verified dataset rate does not automatically make 60/50 Hz (or 1 Hz) receiver input compatible; time alignment, resampling, orientation and calibration still need validation. No patient-facing warnings or medical claims.

References: https://keras.io/api/layers/recurrent_layers/lstm/ and https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html

At verified 60 Hz, a 3-second model window contains 180 rows and 24 features. Dataset schema, units, axes and actual rate still require verification; training remains offline.
