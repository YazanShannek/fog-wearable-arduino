"""Offline research baseline. No patient-facing warnings or live inference."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

DEVICES = ("LEFT_LEG", "RIGHT_LEG", "HAND", "LOWER_BACK")
AXES = ("acc_x", "acc_y", "acc_z", "gyro_x", "gyro_y", "gyro_z")
FEATURES = [f"{d}_{a}" for d in DEVICES for a in AXES]
CLASSES = ["Normal", "Pre-FoG", "FoG"]


def inspect(path):
    df = pd.read_csv(path, nrows=10000)
    print("First 10,000 rows only; verify against dataset documentation.")
    print(df.dtypes.to_string())
    for name in df.columns:
        print(name, "missing:", int(df[name].isna().sum()),
              "examples:", df[name].dropna().head(3).tolist())


def load_segments(path, cfg):
    mapping = cfg["features"]
    if set(mapping) != set(FEATURES) or len(set(mapping.values())) != 24:
        raise ValueError("Provide exactly one distinct source column for each of the 24 features.")
    keys = cfg["recording_columns"]
    subject = cfg["subject_column"]
    if not keys or subject not in keys or len(set(keys)) != len(keys):
        raise ValueError("Recording columns must include participant and all recording boundaries.")
    ts, fog = cfg["timestamp_column"], cfg["fog_column"]
    columns = keys + [ts, fog] + [mapping[f] for f in FEATURES]
    if len(set(columns)) != len(columns):
        raise ValueError("Metadata, target and movement columns must be distinct.")
    rate = float(cfg["rate_hz"])
    unit = {"s": 1., "ms": .001, "us": .000001, "ns": .000000001}[cfg["timestamp_unit"]]
    if not np.isfinite(rate) or rate < 10:
        raise ValueError("Research training requires a verified rate of at least 10 Hz; 1 Hz is bench-only.")
    df = pd.read_csv(path, usecols=columns)
    if df[keys].isna().any().any():
        raise ValueError("Missing participant/recording IDs; resolve before training.")
    label = df[fog]
    if cfg["normal_value"] == cfg["fog_value"]:
        raise ValueError("Normal and FoG labels must be distinct.")
    known = label.isin([cfg["normal_value"], cfg["fog_value"]])
    if not known.all():
        raise ValueError("Unmapped or missing FoG annotations; inspect and explicitly resolve.")
    df["_is_fog"] = (label == cfg["fog_value"]).astype(np.int8)
    scales = np.asarray([cfg["unit_scale"][f] for f in FEATURES], dtype=np.float32)
    if not np.isfinite(scales).all() or (scales == 0).any():
        raise ValueError("Explicit finite, nonzero unit conversion required for every feature.")
    segments = []
    dt_values = []
    for _, g in df.groupby(keys, sort=False, dropna=False):
        t = pd.to_numeric(g[ts], errors="coerce").to_numpy(dtype=np.float64) * unit
        x = g[[mapping[f] for f in FEATURES]].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=np.float32) * scales
        y = g["_is_fog"].to_numpy()
        valid = np.isfinite(t) & np.isfinite(x).all(axis=1)
        dt = np.diff(t)
        pair = valid[1:] & valid[:-1]
        dt_values.extend(dt[pair & (dt > 0) & (dt < 5 / rate)].tolist())
        # Split at gaps, restarts, invalid samples and substantial timing irregularity.
        breaks = np.r_[True, ~pair | (dt < .5 / rate) | (dt > 1.5 / rate)]
        starts = np.flatnonzero(breaks)
        for a, b in zip(starts, np.r_[starts[1:], len(g)]):
            if b > a and valid[a:b].all():
                segments.append((str(g[subject].iloc[a]), t[a:b] - t[a], x[a:b], y[a:b]))
    if not dt_values or abs(1 / np.median(dt_values) - rate) / rate > .05:
        raise ValueError("Timestamp-derived median rate does not match the configured rate within 5%.")
    if not segments:
        raise ValueError("No valid contiguous recordings.")
    return segments


def labels(t, fog, horizon):
    """Label the window END, using future annotations only as training targets."""
    y = np.full(len(t), -1, dtype=np.int8)
    y[fog == 1] = 2
    onsets = t[np.flatnonzero((fog[1:] == 1) & (fog[:-1] == 0)) + 1]
    # A segment beginning during FoG has unknown onset and is not a pre-FoG event.
    ix = np.searchsorted(onsets, t, side="right")
    normal = fog == 0
    future = np.full(len(t), np.inf)
    ok = ix < len(onsets)
    future[ok] = onsets[ix[ok]] - t[ok]
    y[normal & (future <= horizon)] = 1
    # Right-censored non-FoG samples are not known negatives.
    y[normal & (future > horizon) & (t[-1] - t >= horizon)] = 0
    return y


def train(args):
    from sklearn.model_selection import GroupShuffleSplit
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import classification_report, confusion_matrix
    import tensorflow as tf

    cfg = json.loads(Path(args.schema).read_text(encoding="utf-8"))
    segs = load_segments(args.csv, cfg)
    rate = float(cfg["rate_hz"])
    steps = round(args.window * rate)
    stride = max(1, round(args.stride * rate))
    if steps < 2:
        raise ValueError("Window too short.")
    groups = np.array([s[0] for s in segs])
    if len(set(groups)) < 5:
        raise ValueError("At least five independent participants required for this baseline split.")
    idx = np.arange(len(segs))
    train_val, test = next(GroupShuffleSplit(n_splits=1, test_size=.2, random_state=args.seed).split(idx, groups=groups))
    train_rel, val_rel = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=args.seed).split(train_val, groups=groups[train_val]))
    splits = {"train": train_val[train_rel], "validation": train_val[val_rel], "test": test}
    scaler = StandardScaler()
    for i in splits["train"]:
        scaler.partial_fit(segs[i][2])
    xs = [scaler.transform(s[2]).astype(np.float32) for s in segs]
    ys = [labels(s[1], s[3], args.horizon) for s in segs]
    refs = {}
    counts = {}
    for name, ids in splits.items():
        refs[name] = [(int(i), end) for i in ids for end in range(steps - 1, len(ys[i]), stride) if ys[i][end] >= 0]
        counts[name] = np.bincount([int(ys[i][end]) for i, end in refs[name]], minlength=3)
        print(name, "participants:", len(set(groups[ids])), "windows per class:", counts[name].tolist())
        if (counts[name] == 0).any():
            raise ValueError(f"{name} lacks at least one class; review group split and data coverage.")
    weights = (counts["train"].sum() / (3 * counts["train"])).astype(np.float32)
    def dataset(name):
        def generate():
            for i, end in refs[name]:
                label = int(ys[i][end])
                yield xs[i][end - steps + 1:end + 1], np.int32(label), np.float32(weights[label] if name == "train" else 1.)
        ds = tf.data.Dataset.from_generator(generate, output_signature=(
            tf.TensorSpec((steps, 24), tf.float32), tf.TensorSpec((), tf.int32), tf.TensorSpec((), tf.float32)))
        ds = ds.apply(tf.data.experimental.assert_cardinality(len(refs[name])))
        if name == "train":
            ds = ds.shuffle(min(4096, len(refs[name])), seed=args.seed, reshuffle_each_iteration=True)
        return ds.batch(args.batch).prefetch(tf.data.AUTOTUNE)

    tf.keras.utils.set_random_seed(args.seed)
    model = tf.keras.Sequential([
        tf.keras.Input(shape=(steps, 24)),
        tf.keras.layers.LSTM(64, return_sequences=True),
        tf.keras.layers.Dropout(.3), tf.keras.layers.LSTM(32),
        tf.keras.layers.Dense(16, activation="relu"),
        tf.keras.layers.Dense(3, activation="softmax")])
    model.compile(optimizer="adam", loss="sparse_categorical_crossentropy", metrics=["accuracy"])
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=False)
    history = model.fit(dataset("train"), validation_data=dataset("validation"),
                        epochs=args.epochs, callbacks=[tf.keras.callbacks.EarlyStopping(
                            monitor="val_loss", patience=4, restore_best_weights=True)])
    model.save(out / "fog_lstm.keras")
    metadata = {"feature_order": FEATURES, "classes": CLASSES, "rate_hz": rate,
                "window_seconds": args.window, "window_steps": steps, "stride_steps": stride,
                "horizon_seconds": args.horizon, "mean": scaler.mean_.tolist(),
                "scale": scaler.scale_.tolist(), "schema": cfg, "seed": args.seed,
                "split_subjects": {name: sorted(set(groups[ids])) for name, ids in splits.items()},
                "window_counts": {name: c.tolist() for name, c in counts.items()},
                "history": history.history,
                "research_only": True}
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    # Held-out test is opt-in; do not use it repeatedly to select models.
    if args.evaluate_test:
        actual = [int(ys[i][end]) for i, end in refs["test"]]
        pred = model.predict(dataset("test").map(lambda x, y, w: x), verbose=0).argmax(axis=1)
        report = {"classification_report": classification_report(actual, pred, labels=[0,1,2],
                    target_names=CLASSES, output_dict=True, zero_division=0),
                  "confusion_matrix": confusion_matrix(actual, pred, labels=[0,1,2]).tolist()}
        (out / "test_metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
    print("Saved research baseline to", out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    i = sub.add_parser("inspect")
    i.add_argument("--csv", required=True)
    t = sub.add_parser("train")
    t.add_argument("--csv", required=True)
    t.add_argument("--schema", required=True)
    t.add_argument("--output", required=True)
    t.add_argument("--window", type=float, default=3.)
    t.add_argument("--stride", type=float, default=.25)
    t.add_argument("--horizon", type=float, default=15.)
    t.add_argument("--epochs", type=int, default=20)
    t.add_argument("--batch", type=int, default=64)
    t.add_argument("--seed", type=int, default=42)
    t.add_argument("--evaluate-test", action="store_true")
    args = p.parse_args()
    if args.command == "inspect":
        inspect(args.csv)
    else:
        if min(args.window, args.stride, args.horizon, args.epochs, args.batch) <= 0:
            p.error("Positive window, stride, horizon, epochs and batch required.")
        train(args)

if __name__ == "__main__":
    main()
