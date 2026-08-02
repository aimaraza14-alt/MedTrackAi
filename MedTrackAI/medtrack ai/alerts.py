from datetime import datetime

ALERT_RULES = [
    # Heart Rate
    {
        "code": "HR_CRITICAL_HIGH",
        "check": lambda r: r["heart_rate"] > 130,
        "level": "CRITICAL",
        "msg_en": lambda r: f"CRITICAL: Heart Rate {r['heart_rate']} bpm  Severe Tachycardia",
    },
    {
        "code": "HR_HIGH",
        "check": lambda r: 110 < r["heart_rate"] <= 130,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: Heart Rate {r['heart_rate']} bpm (High)",
    },
    {
        "code": "HR_ELEVATED",
        "check": lambda r: 100 < r["heart_rate"] <= 110,
        "level": "INFO",
        "msg_en": lambda r: f"Heart Rate Elevated  {r['heart_rate']} bpm",
    },
    {
        "code": "HR_CRITICAL_LOW",
        "check": lambda r: r["heart_rate"] < 40,
        "level": "CRITICAL",
        "msg_en": lambda r: f"CRITICAL: Heart Rate {r['heart_rate']} bpm  Severe Bradycardia",
    },
    {
        "code": "HR_LOW",
        "check": lambda r: 40 <= r["heart_rate"] < 60,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: Heart Rate {r['heart_rate']} bpm (Bradycardia)",
    },

    # SpO2
    {
        "code": "SPO2_CRITICAL",
        "check": lambda r: r["spo2"] < 90,
        "level": "CRITICAL",
        "msg_en": lambda r: f"CRITICAL: Low Oxygen  SpO2 {r['spo2']}% (Severe Hypoxia)",
    },
    {
        "code": "SPO2_LOW",
        "check": lambda r: 90 <= r["spo2"] < 94,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: Low Oxygen  SpO2 {r['spo2']}%",
    },
    {
        "code": "SPO2_BORDERLINE",
        "check": lambda r: 94 <= r["spo2"] < 95,
        "level": "INFO",
        "msg_en": lambda r: f"SpO2 Borderline  {r['spo2']}% (Watch closely)",
    },

    # Temperature
    {
        "code": "TEMP_HIGH_FEVER",
        "check": lambda r: r["temperature"] >= 39.5,
        "level": "CRITICAL",
        "msg_en": lambda r: f"CRITICAL: High Fever  Temp {r['temperature']}C",
    },
    {
        "code": "TEMP_FEVER",
        "check": lambda r: 38.0 <= r["temperature"] < 39.5,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: Fever  Temp {r['temperature']}C",
    },
    {
        "code": "TEMP_MILD",
        "check": lambda r: 37.5 <= r["temperature"] < 38.0,
        "level": "INFO",
        "msg_en": lambda r: f"Mild Fever  Temp {r['temperature']}C",
    },
    {
        "code": "TEMP_HYPOTHERMIA",
        "check": lambda r: r["temperature"] < 35.0,
        "level": "CRITICAL",
        "msg_en": lambda r: f"CRITICAL: Hypothermia  Temp {r['temperature']}C",
    },
    {
        "code": "TEMP_LOW",
        "check": lambda r: 35.0 <= r["temperature"] < 36.0,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: Low Body Temp  {r['temperature']}C",
    },

    # Blood Pressure
    {
        "code": "BP_CRISIS",
        "check": lambda r: r["sbp"] >= 180 or r["dbp"] >= 110,
        "level": "CRITICAL",
        "msg_en": lambda r: f"CRITICAL: Hypertensive Crisis  BP {r['sbp']}/{r['dbp']} mmHg",
    },
    {
        "code": "BP_HIGH",
        "check": lambda r: 140 <= r["sbp"] < 180 or 90 <= r["dbp"] < 110,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: High BP  {r['sbp']}/{r['dbp']} mmHg",
    },
    {
        "code": "BP_ELEVATED",
        "check": lambda r: 130 <= r["sbp"] < 140,
        "level": "INFO",
        "msg_en": lambda r: f"BP Elevated  {r['sbp']}/{r['dbp']} mmHg",
    },
    {
        "code": "BP_LOW",
        "check": lambda r: r["sbp"] < 90 or r["dbp"] < 60,
        "level": "WARNING",
        "msg_en": lambda r: f"WARNING: Low BP  {r['sbp']}/{r['dbp']} mmHg",
    },
]


def generate_alerts(reading: dict) -> list:
    triggered = []
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}

    for rule in ALERT_RULES:
        try:
            if rule["check"](reading):
                triggered.append({
                    "code":  rule["code"],
                    "level": rule["level"],
                    "msg":   rule["msg_en"](reading),
                    "time":  datetime.now().strftime("%H:%M:%S"),
                })
        except Exception:
            pass

    triggered.sort(key=lambda a: order.get(a["level"], 9))
    return triggered


def get_alert_summary(alerts: list) -> dict:
    return {
        "critical": sum(1 for a in alerts if a["level"] == "CRITICAL"),
        "warning":  sum(1 for a in alerts if a["level"] == "WARNING"),
        "info":     sum(1 for a in alerts if a["level"] == "INFO"),
        "total":    len(alerts),
    }
