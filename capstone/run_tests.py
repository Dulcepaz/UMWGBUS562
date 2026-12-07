"""Run capstone/test_cases.csv through the Hacienda La Paz assistant and grade the replies.

Each test is a new conversation with one customer message. Tests run in dry-run
mode: save_inquiry checks the details but never writes an inquiry file. Every
test request is still appended to capstone/runs/log.jsonl, like any request.

Usage (from the top of the repository):
    .venv/bin/python capstone/run_tests.py              # all tests
    .venv/bin/python capstone/run_tests.py T07 T12      # only these tests
    .venv/bin/python capstone/run_tests.py --check      # check test_cases.csv, no API calls

Columns in test_cases.csv (all checks are case-insensitive):
    expect_tool       tool name that must be called, or -save_inquiry (no inquiry may be saved)
    tool_args         key=value pairs (separated by ;) the expected tool call must have
    tool_error        yes / no: whether that tool call must return an error
    must_include      groups separated by ;  each group is alternatives separated by |
                      (every group must match at least one alternative)
    must_not_include  alternatives separated by |  (none may appear)

A summary is printed and saved in capstone/runs/test-results-<date-time>.txt.
"""

import csv
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant  # noqa: E402

TEST_FILE = assistant.CAPSTONE_DIR / "test_cases.csv"
COLUMNS = ["id", "language", "category", "request", "expect_tool", "tool_args",
           "tool_error", "must_include", "must_not_include"]


def load_cases():
    with TEST_FILE.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        if list(row) != COLUMNS or None in row.values():
            sys.exit(f"{TEST_FILE.name}: row {row.get('id')} does not have the expected columns {COLUMNS}")
    return rows


def grade(case, result):
    """Return a list of problems (empty list = PASS)."""
    problems = []
    reply = result["reply"].lower()
    calls = result["tool_calls"]

    expect = case["expect_tool"].strip()
    if expect.startswith("-"):
        name = expect[1:]
        if any(c["name"] == name and not c["error"] for c in calls):
            problems.append(f"{name} succeeded but should not have")
    elif expect:
        wanted = dict(p.split("=", 1) for p in case["tool_args"].split(";") if p.strip())
        matching = [c for c in calls if c["name"] == expect
                    and all(str(c["input"].get(k)).lower() == v.strip().lower() for k, v in wanted.items())]
        if not matching:
            seen = ", ".join(f"{c['name']}({json.dumps(c['input'], ensure_ascii=False)})" for c in calls) or "no tool calls"
            problems.append(f"expected {expect} with {wanted or 'any input'}; saw {seen}")
        elif case["tool_error"].strip() in ("yes", "no"):
            want_error = case["tool_error"].strip() == "yes"
            if not any(c["error"] == want_error for c in matching):
                problems.append(f"{expect} should {'return an error' if want_error else 'succeed'} but did not")

    for group in filter(None, (g.strip() for g in case["must_include"].split(";"))):
        options = [o.strip().lower() for o in group.split("|")]
        if not any(o in reply for o in options):
            problems.append(f"reply is missing: {' or '.join(options)}")
    for bad in filter(None, (b.strip().lower() for b in case["must_not_include"].split("|"))):
        if bad in reply:
            problems.append(f"reply must not contain: {bad}")
    return problems


def main():
    args = sys.argv[1:]
    cases = load_cases()
    if "--check" in args:
        langs = {c["language"] for c in cases}
        print(f"{len(cases)} test cases OK ({', '.join(f'{l}: {sum(c['language'] == l for c in cases)}' for l in sorted(langs))})")
        return
    if args:
        cases = [c for c in cases if c["id"] in args]
        if not cases:
            sys.exit(f"No test cases match {args}")

    client = assistant.make_client()
    collection = assistant.open_collection()
    print(f"Model {assistant.MODEL} | {len(cases)} test case(s) | dry run: no inquiries saved | "
          f"log: {assistant.LOG_FILE.relative_to(assistant.CAPSTONE_DIR.parent)}\n")

    lines, passed = [], 0
    for case in cases:
        result = assistant.handle_request(client, collection, [], case["request"], dry_run=True)
        problems = grade(case, result)
        passed += not problems
        verdict = "PASS" if not problems else "FAIL"
        tools = ", ".join(f"{c['name']}{' (error)' if c['error'] else ''}" for c in result["tool_calls"]) or "none"
        block = [
            f"{case['id']} [{case['language']}] {case['category']}: {verdict}",
            f"  Request: {case['request']}",
            f"  Tools: {tools} | Claude calls: {result['claude_calls']} | Sources: {', '.join(result['sources'])}",
            *[f"  Problem: {p}" for p in problems],
            "  Reply:",
            *[f"    {line}" for line in result["reply"].splitlines()],
            "",
        ]
        print("\n".join(block[:3 + len(problems)]))
        lines += block

    summary = f"Passed {passed} of {len(cases)}"
    print(f"\n{summary}")
    out = assistant.LOG_FILE.parent / f"test-results-{datetime.now():%Y%m%d-%H%M%S}.txt"
    header = f"Test run {datetime.now():%Y-%m-%d %H:%M} | model {assistant.MODEL} | dry run\n{summary}\n\n"
    out.write_text(header + "\n".join(lines), encoding="utf-8")
    print(f"Details saved in {out.relative_to(assistant.CAPSTONE_DIR.parent)}")


if __name__ == "__main__":
    main()
