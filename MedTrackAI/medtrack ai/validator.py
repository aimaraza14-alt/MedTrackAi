import time
from collections import deque

# absolute hardware limits
HARD_LIMITS = {
    "heart_rate":  (20,   250),
    "temperature": (30.0, 43.0),
    "spo2":        (50.0, 100.0),
    "sbp":         (60,   250),
    "dbp":         (40,   150),
}

# max change allowed per second
MAX_DELTA = {
    "heart_rate":  25,
    "temperature": 0.5,
    "spo2":        5.0,
    "sbp":         20,
    "dbp":         15,
}

SMOOTH_WIN = 3


class RollingBuffer:
    def __init__(self, maxlen=10):
        self._buf = deque(maxlen=maxlen)
        self.last_valid_time = None

    def push(self, r):
        self._buf.append(r)
        self.last_valid_time = time.time()

    def last(self):
        return self._buf[-1] if self._buf else None

    def smooth(self, keys):
        # average last SMOOTH_WIN readings to reduce spikes
        if not self._buf:
            return {}
        recent = list(self._buf)[-SMOOTH_WIN:]
        out = {}
        for k in keys:
            vals = [r[k] for r in recent if k in r]
            if vals:
                out[k] = round(sum(vals) / len(vals), 1)
        return out

    def secs_since_last(self):
        if self.last_valid_time is None:
            return 999
        return time.time() - self.last_valid_time


def _check_limits(r):
    for field, (lo, hi) in HARD_LIMITS.items():
        val = r.get(field)
        if val is None:
            return False, f"missing: {field}"
        if not (lo <= val <= hi):
            return False, f"{field}={val} out of range [{lo},{hi}]"
    return True, "ok"


def _check_spike(r, prev):
    if prev is None:
        return True, "ok"
    for field, max_ch in MAX_DELTA.items():
        c, p = r.get(field), prev.get(field)
        if c is None or p is None:
            continue
        if abs(c - p) > max_ch:
            return False, f"{field} jumped {abs(c - p):.1f} in 1s"
    return True, "ok"


def _check_bp(r):
    # DBP must be less than SBP with at least 10 mmHg gap
    sbp, dbp = r.get("sbp", 0), r.get("dbp", 0)
    if dbp >= sbp:
        return False, f"dbp({dbp}) >= sbp({sbp})"
    if (sbp - dbp) < 10:
        return False, f"pulse pressure too narrow: {sbp}/{dbp}"
    return True, "ok"


class ValidationPipeline:
    def __init__(self, patient_id):
        self.pid = patient_id
        self.buf = RollingBuffer(maxlen=10)
        self.ok_count  = 0
        self.bad_count = 0

    def validate(self, raw) -> dict:
        warnings = []
        prev = self.buf.last()

        ok, reason = _check_limits(raw)
        if not ok:
            self.bad_count += 1
            return {"valid": False, "reason": f"LIMIT: {reason}", "raw": raw}

        ok, reason = _check_bp(raw)
        if not ok:
            self.bad_count += 1
            return {"valid": False, "reason": f"BP: {reason}", "raw": raw}

        ok, reason = _check_spike(raw, prev)
        if not ok:
            warnings.append(f"SPIKE: {reason}")
            smoothed = self.buf.smooth(list(MAX_DELTA.keys()))
            if smoothed:
                for k, v in smoothed.items():
                    raw[k] = v

        if self.buf.secs_since_last() > 15:
            warnings.append("TIMEOUT: no data for 15 seconds")

        self.buf.push(raw)
        self.ok_count += 1
        return {"valid": True, "reading": raw, "warnings": warnings}
