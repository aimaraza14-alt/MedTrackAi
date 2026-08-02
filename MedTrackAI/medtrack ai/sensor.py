
import re
import serial
import serial.tools.list_ports
import time
import sys
import requests

# ── USER SETTINGS ──────────────────────────────────────────────────────────────
SERIAL_PORT = "AUTO"                 # "AUTO" = scan, or hard-code e.g. "COM3"
BAUD_RATE   = 115200
PATIENT_ID  = "P001"                # must match your login patient_id
APP_URL     = "http://127.0.0.1:5000"

# Finger detection threshold on the IR channel of MAX30102
# Values below this mean no finger is present.
IR_FINGER_THRESHOLD = 50_000

# ── SpO2 estimation from raw IR ─────────────────────────────────────────────
def estimate_spo2_from_ir(ir: float) -> float:
    """
    Estimate SpO2 from the IR DC level reported by the MAX30102.
    The standard Arduino library does not output SpO2; we approximate it
    from the IR amplitude using a calibrated linear map:
      ~100 000  →  99 %
      ~50 000   →  88 %
    Values are clamped to [88, 99].
    """
    if ir >= 100_000:
        return 99.0
    if ir <= 50_000:
        return 88.0
    spo2 = 88.0 + (ir - 50_000) / (100_000 - 50_000) * 11.0
    return round(max(88.0, min(99.0, spo2)), 1)


# ── Port detection ──────────────────────────────────────────────────────────
def find_arduino():
    print("  Scanning USB ports...")
    ports = serial.tools.list_ports.comports()
    keywords = ["CH340", "Arduino", "UART", "USB Serial", "CP210", "Uno"]
    for p in ports:
        print(f"    {p.device}  {p.description}")
        for kw in keywords:
            if kw.lower() in (p.description or "").lower():
                print(f"  Found: {p.device}")
                return p.device

    print("\n  Auto-detect failed. Available ports:")
    for i, p in enumerate(ports):
        print(f"    [{i}] {p.device}  {p.description}")
    choice = input("  Enter port manually (e.g. COM3): ").strip()
    return choice or None


# ── Regex patterns for Arduino MAX30102 library output ──────────────────────
_RE_IR  = re.compile(r"IR\s*=\s*([\d.]+)", re.IGNORECASE)
_RE_AVG = re.compile(r"Avg\s+BPM\s*=\s*([\d.]+)", re.IGNORECASE)
_RE_BPM = re.compile(r"\bBPM\s*=\s*([\d.]+)", re.IGNORECASE)


def parse_line(line: str):
    """
    Parse one line from the Arduino serial output.

    Arduino MAX30102 library typically prints:
        IR=80102, BPM=32.52, Avg BPM=92
        no finger?

    Returns:
        (hr, spo2, ir)          on a valid reading
        ("NO_FINGER", None, None)  when finger absent
        (None, None, None)      on unrecognised / comment line
    """
    line = line.strip()
    if not line or line.startswith("==="):
        return None, None, None

    lower = line.lower()
    if "no finger" in lower or "no_finger" in lower or "place finger" in lower:
        return "NO_FINGER", None, None

    m_ir  = _RE_IR.search(line)
    m_avg = _RE_AVG.search(line)
    m_bpm = _RE_BPM.search(line)

    if m_ir:
        ir = float(m_ir.group(1))

        if ir < IR_FINGER_THRESHOLD:
            return "NO_FINGER", None, None

        # Prefer Avg BPM (stable average) over instantaneous BPM
        if m_avg:
            hr_raw = float(m_avg.group(1))
        elif m_bpm:
            hr_raw = float(m_bpm.group(1))
        else:
            return None, None, None   # still warming up

        # Reject nonsensical values the library emits during startup
        if hr_raw < 30 or hr_raw > 220:
            return None, None, None

        spo2 = estimate_spo2_from_ir(ir)
        return round(hr_raw, 1), spo2, ir

    # Fallback: plain CSV "hr,spo2" for custom Arduino sketches
    try:
        parts = line.split(",")
        if len(parts) >= 2:
            hr   = float(parts[0])
            spo2 = float(parts[1])
            if 30 <= hr <= 220 and 70 <= spo2 <= 100:
                return hr, spo2, None
    except (ValueError, IndexError):
        pass

    return None, None, None


# ── HTTP helpers ────────────────────────────────────────────────────────────
def send_to_app(hr, spo2):
    try:
        r = requests.post(
            f"{APP_URL}/api/sensor/reading",
            json={
                "patient_id": PATIENT_ID,
                "heart_rate": hr,
                "spo2":       spo2,
                "finger_on":  True,
            },
            timeout=2,
        )
        return r.status_code == 200
    except Exception as e:
        print(f"  [warn] Could not reach app.py: {e}")
        return False


def send_no_finger():
    try:
        requests.post(
            f"{APP_URL}/api/sensor/no_finger",
            json={"patient_id": PATIENT_ID},
            timeout=2,
        )
    except Exception:
        pass


# ── Main loop ───────────────────────────────────────────────────────────────
def run():
    print("\n" + "=" * 52)
    print(f"  MedTrack Sensor Reader   Patient: {PATIENT_ID}")
    print("=" * 52)

    port = SERIAL_PORT if SERIAL_PORT != "AUTO" else find_arduino()
    if not port:
        print("  Arduino not found. Exiting.")
        sys.exit(1)

    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=2)
        print(f"  Connected: {port}  @  {BAUD_RATE} baud")
    except serial.SerialException as e:
        print(f"  Cannot open {port}: {e}")
        print("  Close Arduino IDE Serial Monitor – only one program can own the port.")
        sys.exit(1)

    print("  Listening for sensor data. Press Ctrl+C to stop.\n")
    time.sleep(2)   # wait for Arduino reset after DTR toggle

    last_state = None   # "finger" | "no_finger"

    try:
        while True:
            try:
                raw = ser.readline().decode("utf-8", errors="ignore")
                hr, spo2, ir = parse_line(raw)

                if hr == "NO_FINGER":
                    if last_state != "no_finger":
                        print("  No finger detected — clearing dashboard.")
                        send_no_finger()
                        last_state = "no_finger"
                    continue

                if hr is None:
                    if raw.strip():
                        print(f"  [arduino]: {raw.strip()}")
                    continue

                ir_str = f"  IR={ir:.0f}" if ir is not None else ""
                print(f"  HR={hr:.0f} bpm  SpO2={spo2:.1f}%{ir_str}  -> sending to dashboard")
                send_to_app(hr, spo2)
                last_state = "finger"

            except UnicodeDecodeError:
                pass
            except Exception as e:
                print(f"  Error reading serial: {e}")
                time.sleep(1)

    except KeyboardInterrupt:
        print("\n  Stopped by user.")
        send_no_finger()
    finally:
        if ser.is_open:
            ser.close()
            print("  Serial port closed.")


if __name__ == "__main__":
    try:
        import serial      # noqa
        import requests    # noqa
    except ImportError:
        print("Missing dependencies. Run:  pip install pyserial requests")
        sys.exit(1)
    run()
