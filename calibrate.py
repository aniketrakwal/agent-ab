"""Calibrate grader.py: run each reference solution N times and compare to the expected failed_check."""
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from grader import grade

EXPECTED = {
    "good_solution": "-",
    "bad_buffer_one": "no_exposure",
    "bad_event_name": "wrong_event_name",
    "bad_crash": "crashed",
    "bad_no_flush": "no_events_at_all",
    "bad_timeout": "timeout",
    "bad_no_conversion": "no_conversion",
}
N = int(sys.argv[1]) if len(sys.argv) > 1 else 2
ts = int(time.time())
jobs = [(name, i, f"cal-{name.replace('_', '')}-{ts}-{i}") for name in EXPECTED for i in range(1, N + 1)]


def run(job):
    name, i, run_id = job
    t0 = time.monotonic()
    r = grade(f"reference/{name}.py", run_id)
    return name, i, run_id, r, time.monotonic() - t0


with ThreadPoolExecutor(max_workers=4) as pool:
    results = list(pool.map(run, jobs))

print(f"{'solution':<16}{'run':<5}{'expected':<18}{'actual':<18}{'passed':<8}{'secs':<6}ok")
bad = 0
for name, i, run_id, r, secs in results:
    ok = r.failed_check == EXPECTED[name] and r.passed == (EXPECTED[name] == "-")
    bad += not ok
    print(f"{name:<16}{i:<5}{EXPECTED[name]:<18}{r.failed_check:<18}{str(r.passed):<8}{secs:<6.0f}{'OK' if ok else 'MISMATCH'}")
    if r.detail:
        print(f"{'':<16}  detail: {r.detail}")
print("CALIBRATION", "PASSED" if not bad else f"FAILED ({bad} mismatches)")
sys.exit(1 if bad else 0)
