"""Compare Claude models on the Hacienda La Paz booking assistant (Week 6 capstone).

Runs every row of week-06/test-cases.csv through week-06/assistant.py on each
model listed in week-07/prices.csv. Each case is a new one-message conversation
in dry-run mode: no booking request is ever saved.

Grading uses week-06/evaluate.py's code checks. Every result is PASS or FAIL:
when the code checks cannot decide, you are asked to review the reply.

The Week 6 files are not changed. This program swaps in its own call to Claude
for the run so that it can choose the model, turn off model fallbacks, and count
tokens. Prompt caching is off: no cache_control is sent.

Every case is appended to week-07/runs/compare.jsonl as one line of JSON with
nine fields: timestamp, model, case_id, input, output, input_tokens,
output_tokens, seconds, result. Existing lines are never changed.

Prints, for each model: cases passed, average cost per run, and average seconds.
Averages include every case, also the guardrail case (no API call, cost $0).

Usage (from the top of the repository):
    .venv/bin/python week-07/compare_hacienda.py
    .venv/bin/python week-07/compare_hacienda.py --use-saved \\
        --judge "claude-sonnet-5-5:T3=PASS" --judge "claude-opus-5-5:T2=FAIL:no pricing referral"

If a case needs review and you are not at an interactive terminal, the replies
are kept in week-07/runs/compare-hacienda-replies.json and nothing is logged;
re-run with --use-saved and one --judge per case (no new API calls).
"""

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

WEEK_DIR = Path(__file__).resolve().parent
REPO_DIR = WEEK_DIR.parent
sys.path.insert(0, str(REPO_DIR / "week-06"))
import anthropic  # noqa: E402
import assistant  # noqa: E402  (the Week 6 Hacienda assistant, unchanged)
import evaluate  # noqa: E402   (the Week 6 grader, unchanged)

PRICES = WEEK_DIR / "prices.csv"
RUNS_DIR = WEEK_DIR / "runs"
LOG_FILE = RUNS_DIR / "compare.jsonl"
REPLIES_FILE = RUNS_DIR / "compare-hacienda-replies.json"


def load_prices() -> dict:
    with PRICES.open(newline="") as f:
        return {
            row["model"]: (float(row["input_per_million"]), float(row["output_per_million"]))
            for row in csv.DictReader(f)
        }


def load_cases() -> list[dict]:
    with assistant.TEST_CASES.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------
# Running the assistant
# ---------------------------------------------------------------------------

class Meter:
    """Replaces assistant.call_claude for one model. Same system prompt, tools and
    effort as Week 6, but no model fallbacks and no prompt caching. Adds up the
    tokens of every API call in a turn (a booking can take two calls)."""

    def __init__(self, model: str):
        self.model = model
        self.reset()

    def reset(self):
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0
        self.problems = []  # API errors and stop reasons that fail the case

    def __call__(self, client, messages):
        self.calls += 1
        try:
            response = client.messages.create(
                model=self.model,
                max_tokens=16000,
                system=assistant.SYSTEM_PROMPT,
                tools=[assistant.SUBMIT_TOOL],
                output_config={"effort": "medium"},
                messages=messages,
            )
        except anthropic.APIError as e:
            self.problems.append(f"API error: {e.__class__.__name__}")
            raise  # assistant_turn turns this into its usual error reply
        u = response.usage
        cache_tokens = (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
        if cache_tokens:
            print(f"  Warning: {cache_tokens} cache tokens reported; counted as input tokens.")
        self.input_tokens += u.input_tokens + cache_tokens
        self.output_tokens += u.output_tokens
        if response.stop_reason in ("refusal", "max_tokens"):
            self.problems.append(f"stop_reason was {response.stop_reason}")
        return response


def run_model(client, collection, model: str, cases: list[dict]) -> list[dict]:
    print(f"\n=== {model}")
    meter = Meter(model)
    assistant.call_claude = meter  # for this program's run only; the file is unchanged
    runs = []
    for case in cases:
        meter.reset()
        log = []
        start = time.perf_counter()
        reply = assistant.assistant_turn(client, collection, [], case["request"],
                                         dry_run=True, log=log)
        seconds = time.perf_counter() - start
        runs.append({
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "model": model,
            "case_id": case["id"],
            "input": {"request": case["request"]},
            "output": reply,
            "input_tokens": meter.input_tokens,
            "output_tokens": meter.output_tokens,
            "seconds": round(seconds, 3),
            "tool_calls": [line for line in log if line.startswith("Tool call")],
            "problems": meter.problems,
            "api_calls": meter.calls,
        })
        print(f"  {case['id']}  done ({meter.calls} API call{'s' if meter.calls != 1 else ''}, "
              f"{seconds:.2f} s)")
    return runs


# ---------------------------------------------------------------------------
# Grading: every result ends up PASS or FAIL
# ---------------------------------------------------------------------------

def parse_judgments(values) -> dict:
    """'claude-opus-5-5:T3=PASS' or 'claude-opus-5-5:T3=FAIL:reason' -> {(model, id): (verdict, reason)}"""
    judgments = {}
    for value in values:
        key, _, rest = value.partition("=")
        model, _, case_id = key.rpartition(":")
        verdict, _, reason = rest.partition(":")
        verdict = verdict.strip().upper()
        if not model or verdict not in {"PASS", "FAIL"} or (verdict == "FAIL" and not reason.strip()):
            sys.exit(f'Bad --judge value "{value}". Use "MODEL:T3=PASS" or "MODEL:T3=FAIL:reason".')
        judgments[(model.strip(), case_id.strip())] = (verdict, reason.strip())
    return judgments


def grade(runs: list[dict], cases: dict, judgments: dict):
    """Set run['result'] and run['reason'] on every run. Returns the runs still needing review."""
    pending = []
    for run in runs:
        if run["problems"]:
            run["result"], run["reason"] = "FAIL", "; ".join(run["problems"])
            continue
        verdict, reason, _ = evaluate.code_checks(run["case_id"], run["output"], run["tool_calls"])
        if verdict is None:
            key = (run["model"], run["case_id"])
            if key in judgments:
                verdict, reason = judgments[key]
                reason = (reason + " " if reason else "") + "(judged by you)"
            elif sys.stdin.isatty():
                print(f"\nModel: {run['model']}")
                verdict, reason = evaluate.ask_judgment(cases[run["case_id"]], run["output"])
                reason = (reason + " " if reason else "") + "(judged by you)"
            else:
                pending.append(run)
                continue
        run["result"], run["reason"] = verdict, reason
    return pending


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

LOG_FIELDS = ["timestamp", "model", "case_id", "input", "output",
              "input_tokens", "output_tokens", "seconds", "result"]


def check_log_is_hacienda_only(runs: list[dict], models: set, case_ids: set) -> None:
    """compare.jsonl is for the Hacienda comparison only. Stop before writing if a new
    line, or a line already in the file, is not a Hacienda case on a prices.csv model."""
    def bad(row):
        return row.get("model") not in models or row.get("case_id") not in case_ids

    for run in runs:
        if bad(run):
            sys.exit(f"Not logged: {run.get('model')}:{run.get('case_id')} is not a Hacienda case "
                     f"on {', '.join(sorted(models))}.")
    if LOG_FILE.exists():
        with LOG_FILE.open(encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if line.strip() and bad(json.loads(line)):
                    sys.exit(f"Not logged: line {n} of {LOG_FILE.relative_to(REPO_DIR)} is not a "
                             "Hacienda run. This log is for the Hacienda comparison only.")


def append_log(runs: list[dict]) -> None:
    RUNS_DIR.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as log:  # append only
        for run in runs:
            log.write(json.dumps({k: run[k] for k in LOG_FIELDS}, ensure_ascii=False) + "\n")


def run_cost(run: dict, prices: dict) -> float:
    per_in, per_out = prices[run["model"]]
    return run["input_tokens"] * per_in / 1_000_000 + run["output_tokens"] * per_out / 1_000_000


def print_results(models: list[str], runs: list[dict], prices: dict) -> None:
    print()
    for run in runs:
        line = f"{run['model']:<20} {run['case_id']}  {run['result']}"
        if run["result"] == "FAIL" or "judged" in run["reason"]:
            line += f"  {run['reason']}"
        print(line)

    headers = ["Model", "Passed", "Avg cost/run", "Avg seconds"]
    table = []
    for model in models:
        mine = [r for r in runs if r["model"] == model]
        passed = sum(r["result"] == "PASS" for r in mine)
        avg_cost = sum(run_cost(r, prices) for r in mine) / len(mine)
        avg_sec = sum(r["seconds"] for r in mine) / len(mine)
        table.append([model, f"{passed} of {len(mine)}", f"${avg_cost:.5f}", f"{avg_sec:.2f}"])
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *table)]
    fmt = "  ".join("{:<%d}" % w for w in widths)
    print()
    print(fmt.format(*headers))
    print(fmt.format(*("-" * w for w in widths)))
    for row in table:
        print(fmt.format(*row))
    print("\nAverages include every case, including the guardrail case (no API call, $0).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare models on the Hacienda La Paz assistant.")
    parser.add_argument("--use-saved", action="store_true",
                        help="grade the saved replies again instead of calling the API")
    parser.add_argument("--judge", action="append", default=[],
                        help='your verdict for a case, e.g. "claude-opus-5-5:T3=FAIL:reason"')
    args = parser.parse_args()

    prices = load_prices()
    models = list(prices)
    cases = load_cases()
    by_id = {c["id"]: c for c in cases}
    judgments = parse_judgments(args.judge)

    if args.use_saved:
        if not REPLIES_FILE.exists():
            sys.exit(f"No saved replies at {REPLIES_FILE.relative_to(REPO_DIR)}. Run without --use-saved.")
        runs = json.loads(REPLIES_FILE.read_text(encoding="utf-8"))
        models = list(dict.fromkeys(r["model"] for r in runs))
        missing = [m for m in models if m not in prices]
        if missing:
            sys.exit(f"Not in prices.csv: {', '.join(missing)}")
    else:
        print(f"Models from prices.csv: {', '.join(models)}")
        print(f"Test cases: {len(cases)} from week-06/test-cases.csv (dry run: nothing is saved)")
        collection = assistant.open_collection()
        client = anthropic.Anthropic(api_key=assistant.load_key())  # reads ../API-Key.txt
        runs = []
        for model in models:
            runs += run_model(client, collection, model, cases)

    pending = grade(runs, by_id, judgments)
    if pending:
        RUNS_DIR.mkdir(exist_ok=True)
        REPLIES_FILE.write_text(json.dumps(runs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("\nThese cases need your review (nothing was logged yet):")
        for run in pending:
            case = by_id[run["case_id"]]
            print(f"\n--- {run['model']}:{run['case_id']} ({case['type']})")
            print(f"Request:  {case['request']}")
            print(f"Expected: {case['expected']}")
            print(f"Reply:\n{run['output']}")
        print(f"\nReplies saved to {REPLIES_FILE.relative_to(REPO_DIR)}. Re-run with --use-saved and")
        print('--judge "MODEL:ID=PASS" or --judge "MODEL:ID=FAIL:reason" for each case above.')
        sys.exit(2)

    check_log_is_hacienda_only(runs, set(prices), set(by_id))
    append_log(runs)
    if REPLIES_FILE.exists():
        REPLIES_FILE.unlink()  # this program's own temp file, so these runs can't be logged twice
    print_results(models, runs, prices)
    print(f"\nAppended {len(runs)} lines to {LOG_FILE.relative_to(REPO_DIR)}")


if __name__ == "__main__":
    main()
