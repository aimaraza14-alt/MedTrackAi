from collections import deque
from datetime import datetime
import model

# normal ranges for each vital
RANGES = {
    "temperature": {"critical_low": 35.0, "low": 36.0, "normal_high": 37.2, "critical_high": 39.5},
    "heart_rate":  {"critical_low": 40,   "low": 60,   "normal_high": 100,  "critical_high": 150},
    "spo2":        {"critical_low": 90,   "low": 94,   "normal_high": 100,  "critical_high": 100},
    "sbp":         {"critical_low": 80,   "low": 90,   "normal_high": 120,  "critical_high": 180},
    "dbp":         {"critical_low": 50,   "low": 60,   "normal_high": 80,   "critical_high": 110},
}

HISTORY_LEN = 120


class VitalsEngine:
    def __init__(self):
        self.history = {}
        self.latest  = {}
        self.alerts  = {}

    def _ensure_pid(self, pid):
        if pid not in self.history:
            self.history[pid] = deque(maxlen=HISTORY_LEN)
            self.alerts[pid]  = []

    def ingest(self, reading: dict) -> dict:
        pid = reading["patient_id"]
        self._ensure_pid(pid)

        enriched = {**reading}
        enriched["status"]     = self._vital_statuses(reading)
        enriched["risk"]       = self._risk_score(reading, enriched["status"])
        enriched["prediction"] = self._predict(reading)
        enriched["alerts"]     = self._gen_alerts(reading, enriched["status"])
        enriched["dt"]         = datetime.fromtimestamp(reading["timestamp"]).strftime("%H:%M:%S")

        self.history[pid].append(enriched)
        self.latest[pid] = enriched

        # prepend new alerts, keep last 20
        for alert in enriched["alerts"]:
            self.alerts[pid].insert(0, {"time": enriched["dt"], "msg": alert})
        self.alerts[pid] = self.alerts[pid][:20]

        return enriched

    def clear_patient(self, pid: str):
        # finger removed, blank the screen
        self.latest.pop(pid, None)

    def _vital_statuses(self, r):
        def classify(key, val):
            ref = RANGES[key]
            if val <= ref["critical_low"]:  return "critical_low"
            if val <  ref["low"]:           return "low"
            if val <= ref["normal_high"]:   return "normal"
            if val <  ref["critical_high"]: return "high"
            return "critical_high"
        return {k: classify(k, r[k]) for k in ("temperature", "heart_rate", "spo2", "sbp", "dbp")}

    def _risk_score(self, r, status):
        # SpO2 weighted highest, then HR, BP, temp
        weights   = {"spo2": 35, "heart_rate": 25, "sbp": 20, "temperature": 12, "dbp": 8}
        penalties = {"normal": 0, "low": 0.3, "high": 0.3, "critical_low": 1.0, "critical_high": 1.0}
        score = sum(weights[v] * penalties.get(status[v], 0) for v in weights)

        # combined BP and SpO2 penalty
        if r["sbp"] > 160 and r["dbp"] > 100:
            score = min(100, score + 15)

        score = round(min(100, score))
        level = "Low" if score <= 20 else ("Moderate" if score <= 45 else ("High" if score <= 70 else "Critical"))
        return {"score": score, "level": level}

    def _predict(self, r):
        conditions = []

        if r["sbp"] >= 140 or r["dbp"] >= 90:
            conf = min(95, 60 + (r["sbp"] - 140) * 0.8 + (r["dbp"] - 90) * 0.6)
            conditions.append(("Hypertension", round(conf), "Elevated BP"))

        if r["sbp"] < 90 or r["dbp"] < 60:
            conf = min(95, 70 + (90 - r["sbp"]) * 0.9)
            conditions.append(("Hypotension", round(conf), "Low BP"))

        if r["spo2"] < 94:
            conf = min(97, 70 + (94 - r["spo2"]) * 5)
            conditions.append(("Hypoxia", round(conf), f"SpO2 {r['spo2']}%"))

        if r["temperature"] >= 38.0:
            tag  = "High Fever" if r["temperature"] >= 39.5 else "Fever"
            conf = min(95, 60 + (r["temperature"] - 38.0) * 20)
            conditions.append((tag, round(conf), f"Temp {r['temperature']}C"))

        if r["heart_rate"] < 60:
            conf = min(90, 60 + (60 - r["heart_rate"]) * 2)
            conditions.append(("Bradycardia", round(conf), f"HR {r['heart_rate']} bpm"))

        if r["heart_rate"] > 100:
            conf = min(90, 55 + (r["heart_rate"] - 100) * 1.2)
            conditions.append(("Tachycardia", round(conf), f"HR {r['heart_rate']} bpm"))

        if r["temperature"] < 36.0:
            conf = min(90, 60 + (36.0 - r["temperature"]) * 20)
            conditions.append(("Hypothermia", round(conf), f"Temp {r['temperature']}C"))

        ml = model.predict(r)

        if not conditions:
            return {
                "condition": "Normal", "confidence": 96,
                "reason": "All vitals within range", "all": [],
                "ml_status": ml["ml_status"], "ml_confidence": ml["ml_confidence"]
            }

        conditions.sort(key=lambda x: x[1], reverse=True)
        best = conditions[0]
        return {
            "condition":     best[0],
            "confidence":    best[1],
            "reason":        best[2],
            "all":           [{"condition": c[0], "confidence": c[1], "reason": c[2]} for c in conditions],
            "ml_status":     ml["ml_status"],
            "ml_confidence": ml["ml_confidence"],
        }

    def _gen_alerts(self, r, status):
        alerts = []
        labels = {
            "temperature": ("Temperature", "C"),
            "heart_rate":  ("Heart Rate", "bpm"),
            "spo2":        ("SpO2", "%"),
            "sbp":         ("Systolic BP", "mmHg"),
            "dbp":         ("Diastolic BP", "mmHg"),
        }
        for key, (label, unit) in labels.items():
            st = status[key]
            if "critical" in st:
                alerts.append(f"CRITICAL: {label} = {r[key]}{unit}")
            elif st in ("low", "high"):
                alerts.append(f"WARNING: {label} = {r[key]}{unit} ({st.upper()})")
        return alerts

    def get_chart_data(self, pid, vital, last_n=60):
        h = list(self.history.get(pid, []))[-last_n:]
        return {"labels": [r["dt"] for r in h], "values": [r[vital] for r in h]}
