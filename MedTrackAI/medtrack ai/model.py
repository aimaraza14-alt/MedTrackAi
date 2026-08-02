import os
import numpy as np
import pandas as pd

MODEL_PATH   = os.path.join(os.path.dirname(__file__), "trained_models", "model_overall_status.pkl")
DATASET_PATH = os.path.join(os.path.dirname(__file__), "Multi-Sensor_Medical_IoT_Dataset.csv")

FEATURES = ["heart_rate", "body_temperature", "spo2_level",
            "blood_pressure_sys", "blood_pressure_dia"]

# map app field names to CSV column names
SIM_TO_MODEL = {
    "heart_rate":  "heart_rate",
    "temperature": "body_temperature",
    "spo2":        "spo2_level",
    "sbp":         "blood_pressure_sys",
    "dbp":         "blood_pressure_dia",
}


def estimate_bp(hr: float, spo2: float) -> tuple:
    # MAX30102 has no BP sensor, estimate from HR and SpO2
    base_sbp = 120.0
    base_dbp = 80.0

    hr_factor   = (hr - 70) * 0.35
    spo2_factor = (98 - spo2) * 0.6

    sbp = base_sbp + hr_factor + spo2_factor
    dbp = base_dbp + (hr_factor * 0.5) + (spo2_factor * 0.3)

    sbp = round(max(85, min(190, sbp)))
    dbp = round(max(50, min(115, dbp)))

    if dbp >= sbp:
        dbp = sbp - 25

    return sbp, dbp


def _make_labels(df):
    # score each row and assign 0=Normal, 1=Warning, 2=Critical
    def score(row):
        s = 0
        hr = row["heart_rate"]
        if hr < 60 or hr > 100:  s += 1
        if hr < 50 or hr > 120:  s += 2
        if hr < 40 or hr > 140:  s += 3

        t = row["body_temperature"]
        if t > 37.5:  s += 1
        if t > 38.0:  s += 2
        if t >= 39.5: s += 3
        if t < 36.0:  s += 1
        if t < 35.0:  s += 3

        o = row["spo2_level"]
        if o < 95:  s += 1
        if o < 92:  s += 2
        if o < 90:  s += 4

        b  = row["blood_pressure_sys"]
        bd = row["blood_pressure_dia"]
        if b >= 130:  s += 1
        if b >= 140:  s += 2
        if b >= 180:  s += 4
        if b < 90:    s += 2
        if b < 80:    s += 4
        if bd >= 90:  s += 1
        if bd >= 110: s += 3
        if bd < 60:   s += 2
        if b >= 140 and o < 94:  s += 2

        return 0 if s == 0 else (1 if s <= 3 else 2)

    df["label"] = df.apply(score, axis=1)
    return df


def _synth_critical(n=300):
    # supplement sparse critical cases in dataset
    np.random.seed(99)
    rows = []
    for _ in range(n):
        c = np.random.randint(0, 5)
        if c == 0:
            hr, t, spo, sbp, dbp = (np.random.uniform(85, 130), np.random.uniform(37, 40.5),
                                    np.random.uniform(75, 90), np.random.uniform(90, 160), np.random.uniform(60, 100))
        elif c == 1:
            hr, t, spo, sbp, dbp = (np.random.uniform(70, 110), np.random.uniform(36.5, 38.5),
                                    np.random.uniform(93, 99), np.random.uniform(180, 210), np.random.uniform(110, 130))
        elif c == 2:
            hr, t, spo, sbp, dbp = (np.random.uniform(25, 42), np.random.uniform(35.5, 37.2),
                                    np.random.uniform(88, 96), np.random.uniform(70, 90), np.random.uniform(40, 62))
        elif c == 3:
            hr, t, spo, sbp, dbp = (np.random.uniform(130, 170), np.random.uniform(39.5, 42),
                                    np.random.uniform(92, 97), np.random.uniform(110, 155), np.random.uniform(70, 100))
        else:
            hr, t, spo, sbp, dbp = (np.random.uniform(35, 55), np.random.uniform(30, 35),
                                    np.random.uniform(85, 95), np.random.uniform(75, 100), np.random.uniform(45, 65))
        rows.append([hr, t, spo, sbp, dbp])
    df = pd.DataFrame(rows, columns=FEATURES)
    df["label"] = 2
    return df


def _synth_warning(n=200):
    # borderline warning cases
    np.random.seed(42)
    rows = []
    for _ in range(n):
        hr  = np.random.choice([np.random.uniform(42, 60), np.random.uniform(100, 130)])
        t   = np.random.choice([np.random.uniform(35, 36), np.random.uniform(38, 39.5)])
        spo = np.random.uniform(90, 95)
        sbp = np.random.uniform(130, 180)
        dbp = np.random.uniform(85, 110)
        rows.append([hr, t, spo, sbp, dbp])
    df = pd.DataFrame(rows, columns=FEATURES)
    df["label"] = 1
    return df


def train():
    from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier, VotingClassifier
    from sklearn.model_selection import train_test_split
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import accuracy_score
    import joblib

    print("[model] Training started...")
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)

    if not os.path.exists(DATASET_PATH):
        print("[model] Dataset not found. Rule-based fallback will run.")
        return None

    df = pd.read_csv(DATASET_PATH)
    df = df.dropna(subset=FEATURES)
    df = _make_labels(df)

    df = pd.concat([df, _synth_critical(300), _synth_warning(200)], ignore_index=True)

    X = df[FEATURES].values
    y = df["label"].values
    print(f"[model] {len(X)} samples  label counts: {dict(zip(*np.unique(y, return_counts=True)))}")

    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)

    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_tr)
    X_te_s = scaler.transform(X_te)

    rf = RandomForestClassifier(n_estimators=300, max_depth=12, min_samples_split=4,
                                min_samples_leaf=2, class_weight="balanced", random_state=42, n_jobs=-1)
    gb = GradientBoostingClassifier(n_estimators=200, max_depth=5, learning_rate=0.08,
                                    subsample=0.85, random_state=42)

    # soft voting averages class probabilities
    mdl = VotingClassifier(estimators=[("rf", rf), ("gb", gb)], voting="soft")
    mdl.fit(X_tr_s, y_tr)

    acc = accuracy_score(y_te, mdl.predict(X_te_s))
    print(f"[model] Accuracy: {acc * 100:.1f}%")

    joblib.dump({
        "model":    mdl,
        "scaler":   scaler,
        "features": FEATURES,
        "classes":  {0: "Normal", 1: "Warning", 2: "Critical"}
    }, MODEL_PATH)
    print(f"[model] Saved: {MODEL_PATH}")
    return mdl


def _load():
    import joblib
    if not os.path.exists(MODEL_PATH):
        train()
    if not os.path.exists(MODEL_PATH):
        return None, None, None
    saved = joblib.load(MODEL_PATH)
    return saved["model"], saved.get("scaler"), saved["features"]


_MODEL, _SCALER, _FEATS = _load()


def predict(reading: dict) -> dict:
    if _MODEL is None:
        return {"ml_status": "Unknown", "ml_confidence": 0.0}

    rev = {v: k for k, v in SIM_TO_MODEL.items()}
    row = [reading.get(rev.get(f, f), reading.get(f, 0)) for f in FEATURES]

    X = np.array([row])
    if _SCALER:
        X = _SCALER.transform(X)

    pred  = _MODEL.predict(X)[0]
    proba = _MODEL.predict_proba(X)[0]
    label = {0: "Normal", 1: "Warning", 2: "Critical"}.get(pred, "Unknown")

    return {"ml_status": label, "ml_confidence": round(float(max(proba)) * 100, 1)}


if __name__ == "__main__":
    # re-run to retrain model
    if os.path.exists(MODEL_PATH):
        os.remove(MODEL_PATH)
    train()
    tests = [
        {"heart_rate": 72,  "temperature": 36.6, "spo2": 98, "sbp": 118, "dbp": 78},
        {"heart_rate": 105, "temperature": 38.8, "spo2": 93, "sbp": 148, "dbp": 94},
        {"heart_rate": 38,  "temperature": 39.8, "spo2": 85, "sbp": 185, "dbp": 112},
    ]
    for t in tests:
        sbp, dbp = estimate_bp(t["heart_rate"], t["spo2"])
        r = predict(t)
        print(f"  HR={t['heart_rate']} SpO2={t['spo2']}  BP est={sbp}/{dbp}  ML={r}")
