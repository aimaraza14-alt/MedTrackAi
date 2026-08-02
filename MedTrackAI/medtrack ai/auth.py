import json, os
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
from flask import session

DB_FILE = os.path.join(os.path.dirname(__file__), "users_db.json")


def _load_db():
    if not os.path.exists(DB_FILE):
        return {}
    with open(DB_FILE, "r") as f:
        try:
            return json.load(f)
        except Exception:
            return {}


def _save_db(db):
    with open(DB_FILE, "w") as f:
        json.dump(db, f, indent=2)


def init_db():
    if not os.path.exists(DB_FILE):
        _save_db({})


def _next_patient_id(db):
    # auto-increment P001, P002...
    existing = [v["patient_id"] for v in db.values() if v.get("patient_id")]
    nums = []
    for pid in existing:
        try:
            nums.append(int(pid[1:]))
        except Exception:
            pass
    return f"P{max(nums, default=0) + 1:03d}"


def login_user(username: str, password: str) -> dict:
    db = _load_db()
    username = username.strip().lower()

    if username not in db:
        return {"ok": False, "error": "Username not found."}

    user = db[username]
    if not check_password_hash(user["password_hash"], password):
        return {"ok": False, "error": "Incorrect password."}

    # last_login drives doctor panel ordering
    db[username]["last_login"] = datetime.now().isoformat()
    _save_db(db)

    session["username"]   = username
    session["role"]       = user["role"]
    session["full_name"]  = user["full_name"]
    session["patient_id"] = user.get("patient_id")
    session.permanent = True

    return {"ok": True, "user": {
        "username":   username,
        "role":       user["role"],
        "full_name":  user["full_name"],
        "patient_id": user.get("patient_id"),
    }}


def signup_user(username, password, full_name, role, email="", age=None, gender=""):
    db = _load_db()
    username = username.strip().lower()

    if not username or not password or not full_name:
        return {"ok": False, "error": "All fields are required."}
    if len(username) < 3:
        return {"ok": False, "error": "Username must be at least 3 characters."}
    if len(password) < 6:
        return {"ok": False, "error": "Password must be at least 6 characters."}
    if username in db:
        return {"ok": False, "error": "Username already taken."}
    if role not in ("patient", "doctor"):
        return {"ok": False, "error": "Invalid role."}

    patient_id = _next_patient_id(db) if role == "patient" else None

    now = datetime.now().isoformat()
    db[username] = {
        "password_hash": generate_password_hash(password),
        "role":          role,
        "full_name":     full_name,
        "email":         email,
        "patient_id":    patient_id,
        "age":           age,
        "gender":        gender,
        "created_at":    now,
        "last_login":    now,
    }
    _save_db(db)
    return {"ok": True, "patient_id": patient_id}


def logout_user():
    session.clear()


def current_user():
    if "username" not in session:
        return None
    return {
        "username":   session["username"],
        "role":       session["role"],
        "full_name":  session["full_name"],
        "patient_id": session.get("patient_id"),
    }


def get_all_patients():
    db = _load_db()
    patients = {}
    for uname, u in db.items():
        if u["role"] == "patient" and u.get("patient_id"):
            patients[u["patient_id"]] = {
                "name":       u["full_name"],
                "age":        u.get("age", "N/A"),
                "gender":     u.get("gender", "N/A"),
                "email":      u.get("email", ""),
                "username":   uname,
                "last_login": u.get("last_login", ""),
            }
    return patients


def get_recent_patient():
    # sort by last_login, return most recent
    patients = get_all_patients()
    if not patients:
        return None, None
    sorted_pids = sorted(
        patients.keys(),
        key=lambda pid: patients[pid].get("last_login", ""),
        reverse=True
    )
    pid = sorted_pids[0]
    return pid, patients[pid]


def require_login(f):
    from functools import wraps
    from flask import redirect, url_for
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user():
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return decorated


def require_doctor(f):
    from functools import wraps
    from flask import redirect, url_for
    @wraps(f)
    def decorated(*args, **kwargs):
        u = current_user()
        if not u:
            return redirect(url_for("login_page"))
        if u["role"] != "doctor":
            return "Access denied. Doctors only.", 403
        return f(*args, **kwargs)
    return decorated
