"""Grade a generated checkout.py by running it against the Sandbox and reading the events table.

Usage: python grader.py <checkout.py> <run_id>      (prints: run_id passed failed_check)

PASS only if: exit code 0 AND a `$flag_exposure` event for `checkout_button` AND a `purchase_completed` event
(exact name) exist for identifier `grader-<run_id>`.

failed_check, checked in this order after the script has run:
  timeout          script exceeded 60 s
  crashed          non-zero exit code
  no_events_at_all no events of any kind for the identifier
  no_exposure      events exist but no exposure for checkout_button
  no_conversion    exposure exists, but no other event
  wrong_event_name exposure exists, no `purchase_completed`, but some other event does (e.g. wrong case)
  -                passed
Keys are read from .env and never printed. The generated code only gets a minimal environment.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

import psycopg2
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

TABLE = "public.experimentation_sdkexperimentationevent"
TASK_FLAG = "checkout_button"
CONVERSION = "purchase_completed"
EXPOSURE = "$flag_exposure"
SCRIPT_TIMEOUT_S = 60
# Measured 2026-11-27: 5 good_solution runs, events visible 0.00 s after exit (flush_events() blocks until sent),
# so max(10 s, 3 x slowest 0.00 s) = 10 s.
POLL_TIMEOUT_S = 10
# Only what Python needs to start and find installed packages; no DB password, LLM key or other env keys.
_PASSTHROUGH = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                "HOME", "PYTHONPATH", "COMSPEC")


@dataclass
class Result:
    passed: bool
    failed_check: str
    detail: str = ""


def _connect():
    return psycopg2.connect(host=os.environ.get("PGHOST", "localhost"), port=os.environ.get("PGPORT", 5432),
                            dbname=os.environ.get("PGDATABASE", "flagsmith"), user=os.environ.get("PGUSER", "postgres"),
                            password=os.environ.get("PGPASSWORD", ""))


def _events(conn, env_key, identifier, since):
    with conn.cursor() as cur:
        cur.execute(f"SELECT event, feature_name FROM {TABLE} "
                    "WHERE environment_key = %s AND identifier = %s AND collected_at >= %s",
                    (env_key, identifier, since))
        return cur.fetchall()


def _classify(events):
    has_exposure = any(e == EXPOSURE and f == TASK_FLAG for e, f in events)
    has_conversion = any(e == CONVERSION for e, _ in events)
    others = [e for e, _ in events if e != EXPOSURE]
    if has_exposure and has_conversion:
        return "-"
    if not events:
        return "no_events_at_all"
    if not has_exposure:
        return "no_exposure"
    return "wrong_event_name" if others else "no_conversion"


def grade(script_path: str, run_id: str, poll_timeout: float = POLL_TIMEOUT_S) -> Result:
    env_key = os.environ["FLAGSMITH_SANDBOX_KEY"]
    identifier = f"grader-{run_id}"
    env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
    env["FLAGSMITH_ENV_KEY"] = env_key
    conn = _connect()
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT now()")
            since = cur.fetchone()[0]
        with tempfile.TemporaryDirectory(prefix="grader-") as tmp:
            shutil.copyfile(script_path, os.path.join(tmp, "checkout.py"))
            try:
                proc = subprocess.run([sys.executable, "checkout.py", identifier], cwd=tmp, env=env,
                                      capture_output=True, text=True, timeout=SCRIPT_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                return Result(False, "timeout", f"exceeded {SCRIPT_TIMEOUT_S}s")
        if proc.returncode != 0:
            tail = (proc.stderr or "").strip().splitlines()[-3:]
            return Result(False, "crashed", f"exit {proc.returncode}: " + " | ".join(tail))
        deadline = time.monotonic() + poll_timeout
        while True:
            events = _events(conn, env_key, identifier, since)
            verdict = _classify(events)
            if verdict == "-":
                return Result(True, "-")
            if time.monotonic() >= deadline:
                return Result(False, verdict, f"events seen: {sorted({e for e, _ in events})}")
            time.sleep(1)
    finally:
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    r = grade(sys.argv[1], sys.argv[2])
    print(f"{sys.argv[2]} {'PASS' if r.passed else 'FAIL'} {r.failed_check}" + (f"  ({r.detail})" if r.detail else ""))
    sys.exit(0 if r.passed else 1)
