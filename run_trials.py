"""Run trials: for each run ID, get the prompt variant from Flagsmith, ask an LLM to instrument checkout.py,
grade the result in the Sandbox, and record the outcome back to Flagsmith (Pilot or Production).

Usage: python run_trials.py --env pilot|production [--n 1] [--start 1] [--concurrency 4]
Resumable: run IDs already in results.csv are skipped. Keys are read from .env and never printed.
"""
import argparse
import csv
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from dotenv import load_dotenv
from flagsmith import EventProcessorConfig, Flagsmith

import grader

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))

FLAG = "agent_prompt"
VARIANTS = ("control", "with_example")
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
    prompt = strip_comments(read("prompts/" + variant + ".md")).strip()
    return prompt + "\n\n" + task.strip() + "\n\nCurrent `checkout.py`:\n\n```python\n" + source + "```\n"


def call_llm(prompt):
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
        r = httpx.post((base or "https://api.anthropic.com").rstrip("/") + "/v1/messages", json=body, timeout=300,
                       headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        r.raise_for_status()
        d = r.json()
        text = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")
        return text, d["usage"]["input_tokens"] + d["usage"]["output_tokens"]
    if provider == "openai":  # also any OpenAI-compatible server via LLM_BASE_URL
        body = {"model": model, os.environ.get("LLM_MAX_TOKENS_PARAM", "max_completion_tokens"): max_tokens,
                "messages": messages}
        if temp:
            body["temperature"] = float(temp)
        r = httpx.post((base or "https://api.openai.com/v1").rstrip("/") + "/chat/completions", json=body, timeout=300,
                       headers={"Authorization": "Bearer " + key})
        r.raise_for_status()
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
    t0 = time.monotonic()
    flag = client.get_experiment_flag(FLAG, identifier=run_id)
    variant = getattr(flag, "variant", None) or flag.value
    if variant not in VARIANTS:
        raise RuntimeError(run_id + ": flag " + repr(FLAG) + " gave variant " + repr(variant) + "; expected one of "
                           + str(VARIANTS) + ". Is the experiment running in this environment?")
    text, tokens = call_llm(build_prompt(variant, api_url, events_url))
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
    a = ap.parse_args()
    key_var, prefix = ENVS[a.env]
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
    failures = 0
    try:
        with ThreadPoolExecutor(max_workers=a.concurrency) as pool:
            futures = {pool.submit(trial, client, r, api_url, events_url): r for r in todo}
            for fut, run_id in futures.items():
                try:
                    print(fut.result())
                except Exception as e:  # no row written, so a rerun retries this run ID
                    failures += 1
                    print("%s: ERROR %s: %s" % (run_id, type(e).__name__, e), file=sys.stderr)
    finally:
        client.close()
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
