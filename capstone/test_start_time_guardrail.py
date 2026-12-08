"""Tool-level test of the start-time / midnight guardrail (no Claude API calls).

Checks that save_inquiry needs a valid start time and applies the midnight rule,
and that management approval (assistant.set_status) refuses an inquiry with no
valid start time or one that ends after midnight.

Isolation: assistant.INQUIRIES_DIR is pointed at a temporary folder that is
deleted at the end, so no real inquiry is written or approved. Nothing is
appended to capstone/runs/log.jsonl. Customer details are fictional.

Usage (from the top of the repository):
    .venv/bin/python capstone/test_start_time_guardrail.py

Results are printed and saved in capstone/runs/start-time-guardrail-<date-time>.txt.
"""

import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant  # noqa: E402

# Fictional customer. Quinceañera = 8 event hours; 2027-05-15 is an available Saturday.
BASE = {
    "full_name": "Marta Prueba", "phone": "555-0190", "email": "marta.prueba@example.com",
    "event_type": "quinceanera", "event_date": "2027-05-15", "guest_count": 120,
    "extra_hours": 0, "language": "es",
}

# Same five cases as the original failure run (save-inquiry-null-start-20261208-162148.txt).
SAVE_CASES = [  # (id, label, overrides, expected "saved" or "rejected")
    ("A", "start_time = None, 0 extra hours", {"start_time": None}, "rejected"),
    ("B", "start_time = '' (empty), 0 extra hours", {"start_time": ""}, "rejected"),
    ("C", "start_time = '20:00', 0 extra hours (ends 04:00)", {"start_time": "20:00"}, "rejected"),
    ("D", "start_time = None, 2 extra hours", {"start_time": None, "extra_hours": 2}, "rejected"),
    ("E", "start_time = '16:00', 0 extra hours (ends 24:00)", {"start_time": "16:00"}, "saved"),
]

# Approval cases: invalid records are written straight to the temporary folder, as an
# inquiry saved before this fix (or edited by hand) would be. Expected "approved" or "refused".
APPROVAL_CASES = [
    ("M1", "pending record with start_time = None", {"start_time": None}, "refused"),
    ("M2", "pending record with start_time = '' (empty)", {"start_time": ""}, "refused"),
    ("M3", "pending record with start_time = '8 PM' (not HH:MM)", {"start_time": "8 PM"}, "refused"),
    ("M4", "pending record with start_time = '20:00' (ends 04:00)", {"start_time": "20:00"}, "refused"),
    ("M5", "pending record with start_time = '15:00' + 2 extra hours (ends 01:00)",
     {"start_time": "15:00", "extra_hours": 2}, "refused"),
    ("M6", "case E inquiry saved by the tool (start 16:00, ends 24:00)", None, "approved"),
]


def write_record(folder, case_id, overrides):
    record = {"id": f"INQ-TEST-{case_id}", "status": "pending",
              "submitted_at": datetime.now().isoformat(timespec="seconds"),
              **BASE, **overrides, "calendar_status": "available"}
    # Each approval case uses its own date so the one-event-per-day rule does not interfere.
    record["event_date"] = f"2027-05-{int(case_id[1:]) + 1:02d}"
    path = folder / f"inquiry-TEST-{case_id}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return record["id"]


def main():
    real_dir = assistant.INQUIRIES_DIR
    tmp = Path(tempfile.mkdtemp(prefix="hacienda-inq-test-"))
    assistant.INQUIRIES_DIR = tmp
    lines = [f"Start-time guardrail test | {datetime.now():%Y-%m-%d %H:%M:%S}",
             "Direct tool calls (no Claude API calls, nothing appended to log.jsonl).",
             "Temporary inquiry folder (deleted afterwards); real capstone/inquiries/ not used.",
             "Fictional customer: Marta Prueba, quinceañera (8 event hours), 120 guests.", ""]
    passed = total = 0
    saved_ids = {}
    try:
        lines.append("save_inquiry")
        for cid, label, overrides, expected in SAVE_CASES:
            result, is_error = assistant.tool_save_inquiry({**BASE, **overrides})
            actual = "rejected" if is_error else "saved"
            ok = actual == expected
            passed, total = passed + ok, total + 1
            if not is_error:
                saved_ids[cid] = result["inquiry_id"]
            lines += [f"  Case {cid}: {label}",
                      f"    expected {expected}, got {actual}: {'PASS' if ok else 'FAIL'}",
                      f"    result: {json.dumps(result, ensure_ascii=False)}"]

        lines += ["", "Management approval (assistant.set_status)"]
        for cid, label, overrides, expected in APPROVAL_CASES:
            inquiry_id = write_record(tmp, cid, overrides) if overrides is not None else saved_ids.get("E")
            if inquiry_id is None:
                actual, detail = "error", "case E was not saved, so there is nothing to approve"
            else:
                try:
                    record = assistant.set_status(inquiry_id, "approved", "tool-level test only")
                    actual, detail = "approved", f"status is now {record['status']}"
                except ValueError as e:
                    actual, detail = "refused", str(e)
            ok = actual == expected
            passed, total = passed + ok, total + 1
            lines += [f"  Case {cid}: {label}",
                      f"    expected {expected}, got {actual}: {'PASS' if ok else 'FAIL'}",
                      f"    detail: {detail}"]
    finally:
        assistant.INQUIRIES_DIR = real_dir
        shutil.rmtree(tmp, ignore_errors=True)

    lines += ["", f"Passed {passed} of {total}",
              f"Temporary folder removed: {not tmp.exists()} | real inquiries folder exists: {real_dir.exists()}"]
    out = assistant.LOG_FILE.parent / f"start-time-guardrail-{datetime.now():%Y%m%d-%H%M%S}.txt"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"Details saved in {out.relative_to(assistant.CAPSTONE_DIR.parent)}")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
