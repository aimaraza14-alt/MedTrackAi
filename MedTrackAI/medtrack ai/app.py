import json, time, os, threading
from flask import (Flask, render_template, jsonify, Response,
                   redirect, url_for, request, session)
from engine import VitalsEngine
from temp_sim import fake_temp
from model import estimate_bp
from alerts import generate_alerts, get_alert_summary
from auth import (init_db, login_user, signup_user, logout_user,
                  current_user, get_all_patients, get_recent_patient,
                  require_login, require_doctor)

app = Flask(__name__)
app.secret_key = "medtrack-secret-2025-change-this"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["PERMANENT_SESSION_LIFETIME"] = 86400

init_db()
engine = VitalsEngine()

# per-patient finger state
_sensor_state = {}
_state_lock   = threading.Lock()


def get_sensor_state(pid):
    with _state_lock:
        if pid not in _sensor_state:
            _sensor_state[pid] = {"finger_on": False, "tick": 0, "last_seen": 0}
        return _sensor_state[pid]


def process_real_reading(pid, hr, spo2):
    # build full reading from real HR and SpO2
    with _state_lock:
        st = _sensor_state.setdefault(pid, {"finger_on": False, "tick": 0, "last_seen": 0})
        st["tick"] += 1
        tick = st["tick"]
        st["finger_on"] = True
        st["last_seen"] = time.time()  # heartbeat timestamp

    temp = fake_temp(tick)
    sbp, dbp = estimate_bp(hr, spo2)

    reading = {
        "patient_id":  pid,
        "timestamp":   time.time(),
        "heart_rate":  hr,
        "spo2":        spo2,
        "temperature": temp,
        "sbp":         sbp,
        "dbp":         dbp,
        "source":      "real_sensor",
        "finger_on":   True,
    }
    engine.ingest(reading)


def process_no_finger(pid):
    # clear data so both screens go blank
    with _state_lock:
        if pid in _sensor_state:
            _sensor_state[pid]["finger_on"] = False
            _sensor_state[pid]["last_seen"] = 0
    engine.clear_patient(pid)


def is_sensor_alive(pid, timeout=5):
    """Check if sensor has sent data in last N seconds"""
    st = get_sensor_state(pid)
    if st["last_seen"] == 0:
        return False
    return (time.time() - st["last_seen"]) < timeout


# login / signup / logout

@app.route("/")
def index():
    user = current_user()
    if not user:
        return redirect(url_for("login_page"))
    if user["role"] == "doctor":
        return redirect(url_for("doctor_dashboard"))
    return redirect(url_for("patient_dashboard", pid=user["patient_id"]))


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if current_user():
        return redirect(url_for("index"))
    error = None
    if request.method == "POST":
        result = login_user(
            request.form.get("username", "").strip(),
            request.form.get("password", "")
        )
        if result["ok"]:
            u = result["user"]
            if u["role"] == "doctor":
                return redirect(url_for("doctor_dashboard"))
            return redirect(url_for("patient_dashboard", pid=u["patient_id"]))
        error = result["error"]
    return render_template("login.html", error=error)


@app.route("/signup", methods=["GET", "POST"])
def signup_page():
    if current_user():
        return redirect(url_for("index"))
    error = success = assigned_id = None
    if request.method == "POST":
        age_raw = request.form.get("age", "").strip()
        age = None
        if age_raw:
            try:
                age = int(age_raw)
            except ValueError:
                error = "Please enter a valid age."

        if not error:
            result = signup_user(
                request.form.get("username", "").strip(),
                request.form.get("password", ""),
                request.form.get("full_name", "").strip(),
                request.form.get("role", "patient"),
                request.form.get("email", "").strip(),
                age,
                request.form.get("gender", "").strip(),
            )
            if result["ok"]:
                assigned_id = result.get("patient_id")
                if request.form.get("role") == "patient":
                    success = f"Account created. Your Patient ID is: {assigned_id}"
                else:
                    success = "Doctor account created. Please log in."
            else:
                error = result["error"]
    return render_template("signup.html", error=error, success=success, assigned_id=assigned_id)


@app.route("/logout")
def logout():
    logout_user()
    return redirect(url_for("login_page"))


# dashboard pages

@app.route("/patient/<pid>")
@require_login
def patient_dashboard(pid):
    user = current_user()
    if user["role"] == "patient" and user["patient_id"] != pid:
        return redirect(url_for("patient_dashboard", pid=user["patient_id"]))
    patients = get_all_patients()
    if pid not in patients:
        return "Patient not found", 404
    return render_template("patient.html", pid=pid, info=patients[pid], current_user=user)


@app.route("/doctor")
@require_doctor
def doctor_dashboard():
    pid, info = get_recent_patient()
    return render_template("doctor.html", recent_pid=pid, recent_info=info,
                           current_user=current_user())


# API endpoints

@app.route("/api/vitals/<pid>")
@require_login
def api_vitals(pid):
    user = current_user()
    if user["role"] == "patient" and user["patient_id"] != pid:
        return jsonify({"error": "Access denied"}), 403
    data = engine.latest.get(pid)
    if not data:
        return jsonify({"no_signal": True})
    return jsonify(data)


@app.route("/api/vitals/doctor/recent")
@require_doctor
def api_vitals_doctor():
    pid, info = get_recent_patient()
    if not pid:
        return jsonify({"no_patient": True})
    data = engine.latest.get(pid)
    if not data:
        return jsonify({"no_signal": True, "patient_id": pid, "patient_info": info})
    return jsonify({**data, "patient_info": info})


@app.route("/api/history/<pid>/<vital>")
@require_login
def api_history(pid, vital):
    user = current_user()
    if user["role"] == "patient" and user["patient_id"] != pid:
        return jsonify({"error": "Access denied"}), 403
    if vital not in ("temperature", "heart_rate", "spo2", "sbp", "dbp"):
        return jsonify({"error": "Unknown vital"}), 400
    return jsonify(engine.get_chart_data(pid, vital))


@app.route("/api/alerts/<pid>")
@require_login
def api_alerts(pid):
    user = current_user()
    if user["role"] == "patient" and user["patient_id"] != pid:
        return jsonify({"error": "Access denied"}), 403
    return jsonify(engine.alerts.get(pid, []))


@app.route("/api/recent_patient")
@require_doctor
def api_recent_patient():
    pid, info = get_recent_patient()
    if not pid:
        return jsonify({"no_patient": True})
    return jsonify({"patient_id": pid, "info": info})


# sensor POST endpoints

@app.route("/api/sensor/reading", methods=["POST"])
def sensor_reading():
    d      = request.get_json(silent=True) or {}
    pid    = d.get("patient_id")
    hr     = d.get("heart_rate")
    spo2   = d.get("spo2")
    finger = d.get("finger_on", True)

    if not pid:
        return jsonify({"ok": False, "error": "patient_id missing"}), 400

    if not finger:
        process_no_finger(pid)
        return jsonify({"ok": True, "status": "no_signal"})

    if hr is None or spo2 is None:
        return jsonify({"ok": False, "error": "hr/spo2 missing"}), 400

    process_real_reading(pid, float(hr), float(spo2))
    return jsonify({"ok": True, "status": "ingested"})


@app.route("/api/sensor/no_finger", methods=["POST"])
def sensor_no_finger():
    d = request.get_json(silent=True) or {}
    pid = d.get("patient_id")
    if pid:
        process_no_finger(pid)
    return jsonify({"ok": True})


# SSE streams

def _sse(data):
    return f"data: {json.dumps(data)}\n\n"


@app.route("/stream/<pid>")
def stream_patient(pid):
    # push vitals every 0.5s via SSE
    def gen():
        while True:
            # Check if finger is on sensor AND sensor is still alive
            st = get_sensor_state(pid)
            if not st["finger_on"] or not is_sensor_alive(pid):
                yield _sse({"no_signal": True})
                time.sleep(0.5)
                continue
            
            # Finger is on — send data
            d = engine.latest.get(pid)
            if d:
                yield _sse({**d, "no_signal": False})
            else:
                yield _sse({"no_signal": True})
            time.sleep(0.5)
    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/stream/doctor")
def stream_doctor():
    # doctor stream sends most recent patient data
    def gen():
        while True:
            pid, info = get_recent_patient()
            if not pid:
                yield _sse({"no_patient": True})
            else:
                # Check if finger is on sensor AND sensor is still alive
                st = get_sensor_state(pid)
                if not st["finger_on"] or not is_sensor_alive(pid):
                    yield _sse({"patient_id": pid, "info": info, "no_signal": True})
                    time.sleep(1)
                    continue
                
                # Finger is on — send data
                d = engine.latest.get(pid)
                if d:
                    yield _sse({"patient_id": pid, "info": info, "data": d, "no_signal": False})
                else:
                    yield _sse({"patient_id": pid, "info": info, "no_signal": True})
            time.sleep(1)
    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    print("\n" + "=" * 55)
    print("  MedTrack Vital Sign Monitor")
    print("  Login  http://127.0.0.1:5000/login")
    print("  Signup http://127.0.0.1:5000/signup")
    print("=" * 55 + "\n")
    app.run(debug=False, threaded=True, use_reloader=False, port=5000)
