"""Run trials: for each run ID, get the prompt variant from Flagsmith, ask an LLM to instrument checkout.py,
grade the result in the Sandbox, and record the outcome back to Flagsmith (Pilot or Production).

Usage: python run_trials.py --env pilot|production [--n 1] [--start 1] [--concurrency 4]
Resumable: run IDs already in results.csv are skipped. Keys are read from .env and never printed.
"""
import argparse
import collections
import csv
import os
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from flagsmith import EventProcessorConfig, Flagsmith

import grader

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))

FLAG = "agent_prompt"
VARIANTS = ("control", "with_example")
DOCS_FILE = {"control": "docs_python.md", "with_example": "docs_python_fixed.md"}  # key with_example = docs fixed
RESULTS = os.path.join(ROOT, "results.csv")
FIELDS = ["run_id", "variant", "passed", "failed_check", "tokens", "duration_s"]
ENVS = {"pilot": ("FLAGSMITH_PILOT_KEY", "pilot"), "production": ("FLAGSMITH_PRODUCTION_KEY", "run")}
_csv_lock = threading.Lock()


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def strip_comments(text):
    return re.sub(r"<!--.*?-->\s*", "", text, flags=re.S)


def build_prompt(variant, api_url, events_url):
    task = read("task.md").format(api_url=api_url, events_url=events_url)
    source = read("sample_app/checkout.py")
    # Design 3: both arms get the same official prompt (step 7 + warnings). The ONLY difference is the docs file.
    # `with_example` is just the flag's variation KEY (locked); it now means "docs fixed".
    prompt = strip_comments(read("prompts/control.md")).strip()
    docs = strip_comments(read("prompts/" + DOCS_FILE[variant])).strip()
    return (prompt + "\n\n" + docs + "\n\n" + task.strip() + "\n\nCurrent `checkout.py`:\n\n```python\n" + source
            + "```\n")


USAGE_LOG = os.path.join(ROOT, "llm_usage.csv")  # one line per HTTP request, 429s included (they may count)
USAGE_HEADER = "timestamp_utc,quota_day,run_id,attempt,status,tokens" + chr(10)
_usage_lock = threading.Lock()
MAX_RETRIES = 6  # on 429: waits ~2, 4, 8, 16, 32 s (+ jitter), or the server's Retry-After if longer
# Free-tier limits (Gemini): ~15 RPM, 500 requests/day, day resets at midnight Pacific.
PACIFIC = ZoneInfo("America/Los_Angeles")
RPM_LIMIT = int(os.environ.get("LLM_RPM", "12"))  # max requests started in any 60 s window
DAILY_CAP = int(os.environ.get("LLM_DAILY_CAP", "450"))  # no new trial is started once this many requests are used
HARD_CAP = int(os.environ.get("LLM_HARD_CAP", "490"))  # 429 retries may use the margin above DAILY_CAP, never beyond


class QuotaReached(Exception):
    pass


def quota_day(now=None):
    """The quota day (Pacific date) a moment belongs to."""
    return (now or datetime.now(timezone.utc)).astimezone(PACIFIC).strftime("%Y-%m-%d")


def next_reset_ist():
    now = datetime.now(timezone.utc).astimezone(PACIFIC)
    reset = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return reset.astimezone(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M IST")


def log_request(run_id, attempt, status, tokens=""):
    now = datetime.now(timezone.utc)
    with _usage_lock:
        new = not os.path.exists(USAGE_LOG)
        with open(USAGE_LOG, "a", encoding="utf-8") as f:
            if new:
                f.write(USAGE_HEADER)
            f.write("%s,%s,%s,%d,%s,%s" % (now.strftime("%Y-%m-%dT%H:%M:%SZ"), quota_day(now), run_id, attempt,
                                           status, tokens) + chr(10))


def requests_today():
    """Requests logged in the current quota day (Pacific)."""
    if not os.path.exists(USAGE_LOG):
        return 0
    day = "," + quota_day() + ","
    with _usage_lock, open(USAGE_LOG, encoding="utf-8") as f:
        return sum(1 for line in f if day in line)


_reserved = 0
_reserve_lock = threading.Lock()


def reserve_trial():
    """Called BEFORE a trial starts (before the exposure is recorded), so a trial never starts that cannot finish.
    Each live trial reserves one request; False means the daily cap is reached."""
    global _reserved
    with _reserve_lock:
        if requests_today() + _reserved >= DAILY_CAP:
            return False
        _reserved += 1
        return True


def release_trial():
    global _reserved
    with _reserve_lock:
        _reserved -= 1


class RateLimiter:
    """Sliding window: at most `per_minute` requests start in any 60 s."""

    def __init__(self, per_minute):
        self.n, self.stamps, self.lock = per_minute, collections.deque(), threading.Lock()

    def acquire(self):
        while True:
            with self.lock:
                now = time.monotonic()
                while self.stamps and now - self.stamps[0] >= 60:
                    self.stamps.popleft()
                if len(self.stamps) < self.n:
                    self.stamps.append(now)
                    return
                wait = 60 - (now - self.stamps[0])
            time.sleep(wait + 0.05)


LIMITER = RateLimiter(RPM_LIMIT)


def post_with_retry(url, run_id, **kwargs):
    """httpx.post, rate limited, with exponential backoff on 429. Every attempt is logged."""
    for attempt in range(1, MAX_RETRIES + 1):
        if attempt > 1 and requests_today() >= HARD_CAP:
            raise QuotaReached("hard cap of %d requests reached during retries" % HARD_CAP)
        LIMITER.acquire()
        r = httpx.post(url, timeout=300, **kwargs)
        log_request(run_id, attempt, r.status_code)
        if r.status_code != 429:
            r.raise_for_status()
            return r
        if attempt == MAX_RETRIES:
            break
        try:
            retry_after = float(r.headers.get("retry-after", 0))
        except ValueError:
            retry_after = 0
        wait = max(2 ** attempt, retry_after) + random.uniform(0, 1)
        print("%s: 429 (requests this quota day: %d); retry %d/%d in %.0fs" % (
            run_id, requests_today(), attempt, MAX_RETRIES - 1, wait), file=sys.stderr)
        time.sleep(wait)
    r.raise_for_status()
    return r


def call_llm(prompt, run_id=""):
    """One call, same model and settings for every run. Returns (text, total_tokens)."""
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    model, key = os.environ["LLM_MODEL"], os.environ["LLM_API_KEY"]
    max_tokens = int(os.environ.get("LLM_MAX_TOKENS", "4096"))
    temp = os.environ.get("LLM_TEMPERATURE")
    base = os.environ.get("LLM_BASE_URL")
    messages = [{"role": "user", "content": prompt}]
    if provider == "anthropic":
        body = {"model": model, "max_tokens": max_tokens, "messages": messages}
        if temp:
            body["temperature"] = float(temp)
        r = post_with_retry((base or "https://api.anthropic.com").rstrip("/") + "/v1/messages", run_id, json=body,
                            headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        d = r.json()
        text = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")
        return text, d["usage"]["input_tokens"] + d["usage"]["output_tokens"]
    if provider == "openai":  # also any OpenAI-compatible server via LLM_BASE_URL
        body = {"model": model, os.environ.get("LLM_MAX_TOKENS_PARAM", "max_completion_tokens"): max_tokens,
                "messages": messages}
        if temp:
            body["temperature"] = float(temp)
        r = post_with_retry((base or "https://api.openai.com/v1").rstrip("/") + "/chat/completions", run_id,
                            json=body, headers={"Authorization": "Bearer " + key})
        d = r.json()
        return d["choices"][0]["message"]["content"], d["usage"]["total_tokens"]
    sys.exit("Unknown LLM_PROVIDER " + repr(provider) + " (use anthropic or openai)")


def extract_code(text):
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", text, flags=re.S)
    return (max(blocks, key=len) if blocks else text).strip() + "\n"


def done_ids():
    if not os.path.exists(RESULTS):
        return set()
    with open(RESULTS, newline="", encoding="utf-8") as f:
        return {row["run_id"] for row in csv.DictReader(f)}


def append_row(row):
    with _csv_lock:
        new = not os.path.exists(RESULTS)
        with open(RESULTS, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)


def trial(client, run_id, api_url, events_url):
    """Returns the results row, or None if the daily request cap stopped it before it started."""
    if not reserve_trial():
        return None
    try:
        return _trial(client, run_id, api_url, events_url)
    finally:
        release_trial()


def _trial(client, run_id, api_url, events_url):
    t0 = time.monotonic()
    flag = client.get_experiment_flag(FLAG, identifier=run_id)
    variant = getattr(flag, "variant", None) or flag.value
    if variant not in VARIANTS:
        raise RuntimeError(run_id + ": flag " + repr(FLAG) + " gave variant " + repr(variant) + "; expected one of "
                           + str(VARIANTS) + ". Is the experiment running in this environment?")
    text, tokens = call_llm(build_prompt(variant, api_url, events_url), run_id)
    code = extract_code(text)
    os.makedirs(os.path.join(ROOT, "runs"), exist_ok=True)
    path = os.path.join(ROOT, "runs", run_id + ".py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    result = grader.grade(path, run_id)
    if result.passed:
        client.track_event("integration_passed", identifier=run_id)
    client.track_event("tokens_used", identifier=run_id, value=tokens)
    client.flush_events()  # send this trial's events now; never rely on the buffer
    row = {"run_id": run_id, "variant": variant, "passed": int(result.passed), "failed_check": result.failed_check,
           "tokens": tokens, "duration_s": round(time.monotonic() - t0, 1)}
    append_row(row)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--env", choices=ENVS, required=True)
    ap.add_argument("--n", type=int, default=1, help="how many run IDs, counting from --start")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--prefix", help="run ID prefix, e.g. pilot2 (default: pilot / run by --env)")
    a = ap.parse_args()
    key_var, prefix = ENVS[a.env]
    prefix = a.prefix or prefix
    api_url = os.environ.get("FLAGSMITH_API_URL", "http://localhost:8000/api/v1/")
    events_url = os.environ.get("FLAGSMITH_EVENTS_URL", "http://localhost:8000/api/")
    missing = [v for v in (key_var, "LLM_MODEL", "LLM_API_KEY") if not os.environ.get(v)]
    if missing:
        sys.exit("Missing in .env: " + ", ".join(missing))
    skip = done_ids()
    ids = ["%s-%04d" % (prefix, i) for i in range(a.start, a.start + a.n)]
    todo = [r for r in ids if r not in skip]
    print("%s: %d to run, %d already in results.csv" % (a.env, len(todo), len(ids) - len(todo)))
    # Default buffer, NOT max_buffer_items=1 (see FINDINGS.md F1); flush after each trial and close() at exit.
    client = Flagsmith(environment_key=os.environ[key_var], api_url=api_url, enable_events=True,
                       event_processor_config=EventProcessorConfig(events_api_url=events_url))
    failures = capped = 0
    try:
        with ThreadPoolExecutor(max_workers=a.concurrency) as pool:
            futures = {pool.submit(trial, client, r, api_url, events_url): r for r in todo}
            for fut, run_id in futures.items():
                try:
                    row = fut.result()
                    if row is None:
                        capped += 1
                    else:
                        print(row)
                except Exception as e:  # no row written, so a rerun retries this run ID
                    failures += 1
                    print("%s: ERROR %s: %s" % (run_id, type(e).__name__, e), file=sys.stderr)
    finally:
        client.close()
    print("LLM requests this quota day (Pacific %s): %d of cap %d (see llm_usage.csv)" % (quota_day(), requests_today(), DAILY_CAP))
    if capped:
        print("STOPPED CLEANLY: daily cap reached; %d run(s) not started (no exposure recorded for them). "
              "Rerun the same command after %s; finished runs are skipped." % (capped, next_reset_ist()))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
