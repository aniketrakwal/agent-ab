"""Analyse results.csv: pass rate, failure reasons, tokens and the 110% token check, per variant, plus one PNG.

Usage: python analyse.py [--prefix run-] [--results results.csv] [--png analysis_<prefix>.png]
  --prefix  only rows whose run_id starts with this (run- = Production, pilot4- = Pilot 4, ...)

Flagsmith's dashboard (chance to beat control, credible interval, sample ratio check) remains the official result.
This script is the local cross-check and does not replace it.

Variant labels: the flag key `with_example` now means "docs fixed" (see EXPERIMENT.md).
"""
import argparse
import collections
import csv
import math
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ARMS = ("control", "with_example")
ARM_LABEL = {"control": "control\n(docs as published)", "with_example": "with_example key\n(docs fixed)"}
ARM_SHORT = {"control": "control (docs as published)", "with_example": "with_example key (docs fixed)"}
TOKEN_LIMIT = 1.10  # EXPERIMENT.md: fixed arm's mean tokens at most 110% of control's
MIN_ARM_RUNS = 150  # EXPERIMENT.md: below this, record a deviation

# Stack order = the order the palette was validated in (adjacent pairs); colour follows the outcome, never its rank.
# Validated with scripts/validate_palette.js (light): all hard checks pass; contrast < 3:1 for four slots, so every
# segment is labelled and the table is printed (the relief rule).
OUTCOMES = ["passed", "crashed", "no_events_at_all", "no_exposure", "no_conversion", "wrong_event_name", "timeout"]
COLOR = {"passed": "#0aac23", "crashed": "#257de0", "no_events_at_all": "#f47230", "no_exposure": "#00b894",
         "no_conversion": "#f2a600", "wrong_event_name": "#ee7fac", "timeout": "#6a4ce2"}
WHITE_TEXT = {"passed", "crashed", "timeout"}  # fills dark enough for white ink; the others take dark ink
INK, INK2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


def outcome(row):
    return "passed" if int(row["passed"]) else row["failed_check"]


def load(path, prefix):
    with open(path, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["run_id"].startswith(prefix)]
    ids = [r["run_id"] for r in rows]
    if len(ids) != len(set(ids)):
        sys.exit("Duplicate run_id rows in results.csv for prefix " + repr(prefix))
    unknown = {r["variant"] for r in rows} - set(ARMS)
    if unknown:
        sys.exit("Unknown variant(s) in results: " + ", ".join(sorted(unknown)))
    return rows


def summarise(rows):
    out = {}
    for arm in ARMS:
        rs = [r for r in rows if r["variant"] == arm]
        n, k = len(rs), sum(int(r["passed"]) for r in rs)
        toks = [int(r["tokens"]) for r in rs]
        out[arm] = dict(n=n, passed=k, lo_hi=wilson(k, n), outcomes=collections.Counter(outcome(r) for r in rs),
                        mean_tokens=(sum(toks) / n if n else float("nan")), median_tokens=(sorted(toks)[n // 2] if n else float("nan")))
    return out


def pct(k, n):
    return "n/a" if n == 0 else "%.0f%%" % (100.0 * k / n)


def report(rows, s, prefix):
    total = len(rows)
    print("Analysis of %d runs with run_id prefix %r\n" % (total, prefix))
    print("Arm split (expected about 50/50; Flagsmith's sample ratio check is the official one)")
    for arm in ARMS:
        print("  %-30s %4d  (%s)" % (ARM_SHORT[arm], s[arm]["n"], pct(s[arm]["n"], total)))
    print("\n1. Pass rate per variant (integration_passed), 95% Wilson interval")
    for arm in ARMS:
        a = s[arm]
        lo, hi = a["lo_hi"]
        ci = "n/a" if a["n"] == 0 else "%.0f%% to %.0f%%" % (100 * lo, 100 * hi)
        print("  %-30s %3d / %-3d = %-5s  [%s]" % (ARM_SHORT[arm], a["passed"], a["n"], pct(a["passed"], a["n"]), ci))
    print("\n2. Outcomes per variant (counts; failed_check, '-' = passed)")
    seen = [o for o in OUTCOMES if any(s[a]["outcomes"].get(o) for a in ARMS)]
    extra = sorted({o for a in ARMS for o in s[a]["outcomes"]} - set(OUTCOMES))
    cols = seen + extra
    print("  %-18s" % "" + "".join("%-30s" % ARM_SHORT[a] for a in ARMS))
    for o in cols:
        print("  %-18s" % o + "".join("%-30s" % ("%d (%s)" % (s[a]["outcomes"].get(o, 0), pct(s[a]["outcomes"].get(o, 0), s[a]["n"]))) for a in ARMS))
    print("\n3. Tokens per run (input + output)")
    for arm in ARMS:
        print("  %-30s mean %7.1f   median %s   (n=%d)" % (ARM_SHORT[arm], s[arm]["mean_tokens"], s[arm]["median_tokens"], s[arm]["n"]))
    c, f = s["control"]["mean_tokens"], s["with_example"]["mean_tokens"]
    print("\n4. Token check: fixed arm's mean tokens <= %.0f%% of control's mean" % (100 * TOKEN_LIMIT))
    if s["control"]["n"] and s["with_example"]["n"]:
        ratio = f / c
        ok = ratio <= TOKEN_LIMIT
        print("  %.1f / %.1f = %.1f%%  ->  %s" % (f, c, 100 * ratio, "PASS" if ok else "FAIL"))
        print("  (also required by the decision rule and NOT computed here: the dashboard must not show a >=95% chance")
        print("   that the fixed arm uses more tokens.)")
    else:
        print("  not computable: an arm has no runs")
    if prefix.startswith("run-"):
        for arm in ARMS:
            if s[arm]["n"] < MIN_ARM_RUNS:
                print("\nDEVIATION: %s has %d runs (< %d): record it in EXPERIMENT.md." % (arm, s[arm]["n"], MIN_ARM_RUNS))


def _loadable_font():
    """First font that matplotlib can really load. (On one machine the bundled DejaVu files were corrupt.)"""
    from matplotlib import font_manager, ft2font
    for name in ("Segoe UI", "Arial", "Calibri", "Verdana", "Tahoma", "DejaVu Sans"):
        try:
            ft2font.FT2Font(font_manager.findfont(name, fallback_to_default=False))
            return name
        except Exception:
            continue
    return "sans-serif"


def chart(rows, s, prefix, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    plt.rcParams["font.family"] = _loadable_font()

    total = len(rows)
    present = [o for o in OUTCOMES if any(s[a]["outcomes"].get(o) for a in ARMS)]
    fig, ax = plt.subplots(figsize=(10, 4.4), facecolor=SURFACE)
    ax.set_facecolor(SURFACE)
    ys = {"control": 1, "with_example": 0}
    bar_h = 0.46
    for arm in ARMS:
        n = s[arm]["n"]
        left = 0.0
        for o in present:
            k = s[arm]["outcomes"].get(o, 0)
            if not n or not k:
                continue
            w = 100.0 * k / n
            # 2px surface gap between segments; thin bar; segment starts flush at the baseline
            ax.barh(ys[arm], w, left=left, height=bar_h, color=COLOR[o], edgecolor=SURFACE, linewidth=2, zorder=3)
            if w >= 7:
                ax.text(left + w / 2, ys[arm], str(k), ha="center", va="center", fontsize=10, fontweight="bold",
                        color="#ffffff" if o in WHITE_TEXT else INK, zorder=4)
            left += w
        a = s[arm]
        ax.text(102, ys[arm], "%d of %d passed\n%s" % (a["passed"], n, pct(a["passed"], n)), ha="left", va="center",
                fontsize=11, color=INK, fontweight="bold", clip_on=False)
    ax.set_xlim(0, 100)
    ax.set_ylim(-0.6, 1.6)
    ax.set_yticks([ys[a] for a in ARMS])
    ax.set_yticklabels([ARM_LABEL[a] + "\nn=%d" % s[a]["n"] for a in ARMS], fontsize=10, color=INK)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"], fontsize=9, color=INK2)
    ax.set_xlabel("share of runs", fontsize=9, color=INK2)
    ax.xaxis.grid(True, color=GRID, linewidth=1, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(axis="both", length=0)
    handles = [Patch(facecolor=COLOR[o], edgecolor=SURFACE, label=o.replace("_", " ")) for o in present]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=len(handles), frameon=False,
              fontsize=9, labelcolor=INK, handlelength=1.2, columnspacing=1.4)
    fig.suptitle("Integration pass rate and outcome breakdown by variant", x=0.02, ha="left", fontsize=13,
                 color=INK, fontweight="bold")
    fig.text(0.02, 0.885, "run_id prefix %r, %d runs. Segment numbers are run counts; every outcome that is not "
             "'passed' is a failure reason." % (prefix, total), fontsize=9, color=INK2, ha="left")
    fig.subplots_adjust(left=0.2, right=0.84, top=0.82, bottom=0.28)
    fig.savefig(png, dpi=160, facecolor=SURFACE)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prefix", default="run-", help="run_id prefix to analyse (default run-)")
    ap.add_argument("--results", default=os.path.join(ROOT, "results.csv"))
    ap.add_argument("--png", help="output PNG (default analysis_<prefix>.png)")
    a = ap.parse_args()
    rows = load(a.results, a.prefix)
    if not rows:
        sys.exit("No rows with run_id prefix %r in %s" % (a.prefix, a.results))
    s = summarise(rows)
    report(rows, s, a.prefix)
    png = a.png or os.path.join(ROOT, "analysis_%s.png" % a.prefix.strip("-_ "))
    chart(rows, s, a.prefix, png)
    print("\nChart saved: " + png)


if __name__ == "__main__":
    main()
