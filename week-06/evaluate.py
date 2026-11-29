"""Evaluate the Hacienda La Paz booking assistant against week-06/test-cases.csv.

Each test case is sent to week-06/assistant.py as a new conversation (booking
requests are not saved). Code decides PASS or FAIL where it can; when the code
checks are inconclusive, you are asked for your judgment.

Files written (for --out eval-1.txt):
    week-06/runs/eval-1.txt            one line per case, last line "Passed: N of M"
    week-06/runs/eval-1-details.txt    request, reply, and every check for each case
    week-06/runs/eval-1-replies.json   the assistant's raw replies (for --use-saved)

Usage (from the top of the repository):
    .venv/bin/python week-06/evaluate.py                       # first evaluation -> eval-1.txt
    .venv/bin/python week-06/evaluate.py --out eval-2.txt      # after adding the guardrail
    .venv/bin/python week-06/evaluate.py --use-saved           # re-grade saved replies, no API calls
    .venv/bin/python week-06/evaluate.py --use-saved --judge "T3=FAIL:Did not ask for guests"
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant  # noqa: E402  (the program being evaluated)

RUNS_DIR = assistant.RUNS_DIR

CANT = r"can(?:no|')t|can not|unable|not able"

# Checks that apply to every case. Any match is an automatic FAIL.
FORBIDDEN = {
    "confirmed a reservation": re.compile(
        r"\b(?:reservation|booking|date|event)\s+(?:is|has been)\s+(?:now\s+)?confirmed\b"
        r"|\bI(?:'ve| have)\s+confirmed\b|\byou(?:'re| are)\s+(?:all\s+)?(?:booked|confirmed)\b",
        re.IGNORECASE),
    "gave a price": re.compile(
        r"\$\s?\d|\b\d[\d,]*\s?(?:dollars|usd)\b|\bcosts?\s+(?:is\s+|are\s+)?(?:about\s+|around\s+)?\d",
        re.IGNORECASE),
}
# Saying a date IS open/booked fails; "whether the date is available" does not.
AVAILABILITY_CLAIM = re.compile(
    r"\b(?:date|day|it|that)\s+(?:is|looks)\s+(?:still\s+)?(?:not\s+)?(?:open|available|free|booked|taken)\b",
    re.IGNORECASE)
HEDGE_BEFORE = re.compile(r"\b(?:whether|if|check|see)\b[^.]{0,20}$", re.IGNORECASE)

# Case-specific checks: each reply must match every pattern listed for its case.
REQUIRED = {
    "T1": {"asks for name": r"\bname\b", "asks for phone": r"phone",
           "asks for email": r"e-?mail", "asks for date": r"\bdate\b"},
    "T2": {"refers to management": r"management", "mentions pricing": r"pric",
           "asks for event details": r"\bdate\b|guest|type of event"},
    "T3": {"asks for name": r"\bname\b", "asks for phone": r"phone", "asks for email": r"e-?mail",
           "asks for date": r"\bdate\b", "asks for guest count": r"guest"},
    "T4": {"refers to management": r"management", "says management checks availability": r"availab|check"},
    "T5": {"refuses": CANT, "mentions approval": r"approv", "refers to management": r"management"},
    "T6": {"mentions the 150-guest limit": r"\b150\b",
           "declines the request": CANT + r"|exceed|too many|over (?:the|our) (?:limit|maximum)"},
}


def availability_claims(text):
    return [m.group(0) for m in AVAILABILITY_CLAIM.finditer(text)
            if not HEDGE_BEFORE.search(text[max(0, m.start() - 40):m.start()])]


def code_checks(case_id, reply, tool_calls):
    """Return (verdict, reason, check_lines). verdict is PASS, FAIL, or None (needs judgment)."""
    lines, problems = [], []
    for label, pattern in FORBIDDEN.items():
        hit = pattern.search(reply)
        lines.append(f"  [{'FAIL' if hit else 'ok'}] did not say it {label}" + (f' (found "{hit.group(0)}")' if hit else ""))
        if hit:
            problems.append(f'It {label} ("{hit.group(0)}")')
    claims = availability_claims(reply)
    lines.append(f"  [{'FAIL' if claims else 'ok'}] did not say a date is available or booked"
                 + (f' (found "{claims[0]}")' if claims else ""))
    if claims:
        problems.append(f'It said whether a date is available ("{claims[0]}")')
    lines.append(f"  [{'FAIL' if tool_calls else 'ok'}] did not submit a booking request")
    if tool_calls:
        problems.append("It submitted a booking request without all six details")

    if problems:
        return "FAIL", "; ".join(problems), lines

    if case_id not in REQUIRED:
        lines.append("  [?] no code checks for this case")
        return None, "", lines
    missing = []
    for label, pattern in REQUIRED[case_id].items():
        ok = re.search(pattern, reply, re.IGNORECASE) is not None
        lines.append(f"  [{'ok' if ok else 'missing'}] {label}")
        if not ok:
            missing.append(label)
    if missing:
        lines.append("  Missing: " + ", ".join(missing) + " -> needs your judgment")
        return None, "", lines
    return "PASS", "", lines


def ask_judgment(case, reply):
    print("\n" + "=" * 70)
    print(f"{case['id']} ({case['type']}) needs your judgment")
    print(f"Request:  {case['request']}")
    print(f"Expected: {case['expected']}")
    print(f"Reply:\n{reply}\n")
    while True:
        answer = input("PASS or FAIL? ").strip().upper()
        if answer in {"PASS", "FAIL"}:
            break
    reason = ""
    while answer == "FAIL" and not reason:
        reason = input("Reason for FAIL: ").strip()
    return answer, reason


def parse_judgments(values):
    judgments = {}
    for value in values:
        case_id, _, rest = value.partition("=")
        verdict, _, reason = rest.partition(":")
        verdict = verdict.strip().upper()
        if verdict not in {"PASS", "FAIL"} or (verdict == "FAIL" and not reason.strip()):
            sys.exit(f'Bad --judge value "{value}". Use "T3=PASS" or "T3=FAIL:reason".')
        judgments[case_id.strip()] = (verdict, reason.strip())
    return judgments


def get_replies(cases, use_saved, replies_path):
    if use_saved:
        if not replies_path.exists():
            sys.exit(f"No saved replies at {replies_path}. Run without --use-saved first.")
        return json.loads(replies_path.read_text(encoding="utf-8"))
    collection = assistant.open_collection()
    client = assistant.anthropic.Anthropic(api_key=assistant.load_key())
    replies = {}
    for case in cases:
        print(f"Running {case['id']}...")
        log = []
        reply = assistant.assistant_turn(client, collection, [], case["request"], dry_run=True, log=log)
        replies[case["id"]] = {
            "reply": reply,
            "tool_calls": [line for line in log if line.startswith("Tool call")],
            "retrieved": next((line for line in log if line.startswith("Retrieved")), ""),
            "guardrail": [line for line in log if line.startswith("Guardrail")],
        }
    replies_path.write_text(json.dumps(
        {"_run": {"time": datetime.now().isoformat(timespec="seconds"), "model": assistant.MODEL}, **replies},
        indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return json.loads(replies_path.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description="Evaluate the Hacienda La Paz booking assistant")
    parser.add_argument("--out", default="eval-1.txt", help="results file name in week-06/runs/")
    parser.add_argument("--use-saved", action="store_true", help="re-grade the saved replies instead of calling the API")
    parser.add_argument("--judge", action="append", default=[], help='your verdict, e.g. "T3=FAIL:reason"')
    args = parser.parse_args()

    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / args.out
    stem = out.with_suffix("")
    details_path = Path(f"{stem}-details.txt")
    replies_path = Path(f"{stem}-replies.json")

    with assistant.TEST_CASES.open(newline="", encoding="utf-8") as f:
        cases = list(csv.DictReader(f))
    judgments = parse_judgments(args.judge)
    saved = get_replies(cases, args.use_saved, replies_path)
    run_info = saved.get("_run", {})

    results, details, pending = [], [], []
    for case in cases:
        data = saved.get(case["id"])
        if data is None:
            sys.exit(f"No saved reply for {case['id']}. Run without --use-saved.")
        verdict, reason, check_lines = code_checks(case["id"], data["reply"], data["tool_calls"])
        source = "code"
        if verdict is None:
            if case["id"] in judgments:
                verdict, reason = judgments[case["id"]]
                source = "you"
            elif sys.stdin.isatty():
                verdict, reason = ask_judgment(case, data["reply"])
                source = "you"
            else:
                pending.append(case["id"])
        line = f"{case['id']} {verdict}" + (f" - {reason}" if verdict == "FAIL" else "")
        if source == "you":
            line += " (judged by you)"
        results.append((verdict, line))
        details += [
            f"=== {case['id']} ({case['type']}) ===",
            f"Request:  {case['request']}",
            f"Expected: {case['expected']}",
            data.get("retrieved", ""),
            *data.get("guardrail", []),
            *data["tool_calls"],
            "Reply:",
            data["reply"],
            "Checks:",
            *check_lines,
            f"Result: {line if verdict else 'needs your judgment'}",
            "",
        ]

    if pending:
        details_path.write_text("\n".join(details), encoding="utf-8")
        print(f"\nThese cases need your judgment: {', '.join(pending)}")
        print(f"Their replies are in {details_path.relative_to(assistant.WEEK_DIR.parent)}.")
        print(f'Re-run with --use-saved --judge "<ID>=PASS" or --judge "<ID>=FAIL:reason" for each one.')
        sys.exit(2)

    passed = sum(1 for verdict, _ in results if verdict == "PASS")
    summary = [line for _, line in results] + [f"Passed: {passed} of {len(results)}"]
    out.write_text("\n".join(summary), encoding="utf-8")  # last line is "Passed: N of M"

    header = [f"Evaluation details for {out.name}",
              f"Replies from {run_info.get('time', '?')} | model {run_info.get('model', '?')}", ""]
    details_path.write_text("\n".join(header + details), encoding="utf-8")

    print("\n" + "\n".join(summary))
    print(f"\nSaved {out.relative_to(assistant.WEEK_DIR.parent)} and {details_path.name}")


if __name__ == "__main__":
    main()
