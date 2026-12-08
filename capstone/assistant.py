"""Hacienda La Paz customer assistant: core logic (GBUS 562 capstone).

Hacienda La Paz is a fictional event venue. This module is shared by the
customer chat page (app.py), the management page (management.py) and the
tests (run_tests.py).

Course techniques
  - Prompt engineering: SYSTEM_PROMPT sets the role, the rules, and the seven
    booking details to collect (including the event start time). Replies are in the customer's language
    (English or Spanish).
  - RAG with a vector database: the Markdown documents in hacienda-docs/ are
    split into short passages and stored in Chroma (capstone/chroma-db/,
    git-ignored). Each customer message retrieves the closest passages, which
    are sent to Claude with the message.
  - Tool use: three tools run in code, because code gets them exactly right:
      check_date     looks up one date in booking-calendar.csv
      estimate_cost  package price + extra hours, 25% deposit, midnight rule
      save_inquiry   saves a booking inquiry as "pending" for management
  - Guardrails in code: at most 150 guests; events must end by midnight, and
    an inquiry needs a valid start time to be saved or approved; reserved dates
    cannot be requested; every inquiry is saved as "pending"; only
    management.py can approve, and never two events on one date.

Every customer request appends one JSON line to capstone/runs/log.jsonl with
exactly seven fields: timestamp, model, input, output, input_tokens,
output_tokens, seconds (tokens and seconds are totals across all Claude calls
made for that request).

The API key is read from API-Key.txt in the folder above the repository. It is
never printed, logged, or saved.
"""

import csv
import hashlib
import json
import re
import sys
import time
import unicodedata
import uuid
from datetime import date, datetime
from pathlib import Path

import anthropic
import chromadb

CAPSTONE_DIR = Path(__file__).resolve().parent
DOCS_DIR = CAPSTONE_DIR / "hacienda-docs"
CALENDAR_FILE = DOCS_DIR / "booking-calendar.csv"
PACKAGES_FILE = DOCS_DIR / "event-packages.md"
DB_DIR = CAPSTONE_DIR / "chroma-db"        # git-ignored; rebuilt from DOCS_DIR
INQUIRIES_DIR = CAPSTONE_DIR / "inquiries"  # git-ignored; holds customer contact details
LOG_FILE = CAPSTONE_DIR / "runs" / "log.jsonl"
KEY_FILE = CAPSTONE_DIR.parent.parent / "API-Key.txt"  # folder that contains the repo

MODEL = "claude-sonnet-5-5"
EFFORT = "medium"
COLLECTION = "hacienda-capstone"
TOP_K = 6
MAX_GUESTS = 150
CLOSING_HOUR = 24          # all events must end by midnight
EXTRA_HOUR_PRICE = 500     # USD per additional event hour (event-packages.md)
DEPOSIT_RATE = 0.25        # nonrefundable deposit (payment-policy.md)
MAX_TOOL_ROUNDS = 6        # safety stop for the tool loop

LOG_FIELDS = ["timestamp", "model", "input", "output", "input_tokens", "output_tokens", "seconds"]

SYSTEM_PROMPT = """\
You are the customer assistant for Hacienda La Paz, a fictional ranch-style event \
venue. You help customers with questions about event packages, prices, date \
availability, venue rules, payments, and booking requests. Today's date is {today}.

Where your facts come from
- Use only the passages in the <sources> block of each message and the results of \
your tools. Do not use outside knowledge and do not invent prices, dates, services, \
or policies.
- If the sources and tools do not answer a question, say you do not have that \
information and that management can answer it.

Tools: always use them instead of working things out yourself
- check_date: whenever the customer asks about a specific date or gives a date for a \
booking. Convert the date to YYYY-MM-DD. If the customer gives no year and it is not \
clear from the conversation, ask for the year. Availability is always preliminary: \
never promise or hold a date.
- estimate_cost: whenever you give a total, an extra-hours cost, a deposit, or a \
balance. Never do the arithmetic yourself. Extra hours need a start time so the \
midnight rule can be checked; ask for one if the customer has not given it.
- save_inquiry: only after the customer has given all seven required details (full name, \
phone number, email address, event type, event date, guest count, and event start time). \
If the start time is missing, ask for it before saving; never guess or assume one. \
Convert it to 24-hour HH:MM. Read back the details, then call it once. Never call it \
with made-up or placeholder details.

Rules you must always follow
- Only management can approve and confirm a reservation. Never say a reservation is \
confirmed, booked, approved, or guaranteed. A saved inquiry is pending management review.
- You cannot take payments, change the calendar, or send anything outside this chat.
- The maximum is 150 guests, without exceptions. Guest counts above a package's \
included guests need a management quote; there is no approved price per extra guest.
- All events must end by midnight, counting the package's event hours plus any extra \
hours from the start time. Setup and cleaning time are separate from event hours.
- Monday through Thursday need special management approval. Dates outside January to \
June 2027 are not on the calendar and must be referred to management.
- Cancellation refunds beyond the nonrefundable deposit, rescheduling, and payment \
arrangements for events less than 30 days away are decided by management.
- When a tool returns an error, explain it to the customer in plain words and offer \
an allowed alternative.

Language and style
- Reply in the language of the customer's latest message (English or Spanish). The \
sources are in English: translate them faithfully.
- Write prices as $10,000 in both languages.
- Be friendly, brief and clear. Use short paragraphs or simple "-" lists. Ask only \
for the booking details that are still missing, a few at a time."""

EVENT_TYPES = ["wedding", "quinceanera", "birthday_party", "corporate_event", "family_gathering"]

TOOLS = [
    {
        "name": "check_date",
        "description": (
            "Look up one event date in the Hacienda La Paz booking calendar (January to June "
            "2027). Returns the day of the week and the status: available (preliminary only), "
            "reserved (unavailable), special_request (weekday, needs management approval), or "
            "outside_calendar (refer to management). Use it for every date question."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "event_date": {"type": "string", "description": "The date as YYYY-MM-DD"},
            },
            "required": ["event_date"],
            "additionalProperties": False,
        },
    },
    {
        "name": "estimate_cost",
        "description": (
            "Estimate the cost of an event package: package price, cost of extra event hours "
            "($500 per hour), total, 25% nonrefundable deposit and 75% balance. Checks that the "
            "event ends by midnight. Extra hours need a start time. Returns an error if the "
            "request breaks a venue rule."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "event_type": {"type": "string", "enum": EVENT_TYPES},
                "extra_hours": {"type": "integer", "description": "Additional event hours, 0 if none"},
                "start_time": {
                    "type": ["string", "null"],
                    "description": "Event start time in 24-hour HH:MM (e.g. 17:00), or null if unknown",
                },
                "guest_count": {
                    "type": ["integer", "null"],
                    "description": "Expected number of guests, or null if unknown",
                },
            },
            "required": ["event_type", "extra_hours", "start_time", "guest_count"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_inquiry",
        "description": (
            "Save the customer's booking inquiry for management review. Call only after the "
            "customer has given all seven required details, including the event start time. "
            "This does NOT confirm or approve anything: the inquiry is saved with status pending. "
            "Returns an error if a detail is missing or breaks a venue rule (over 150 guests, "
            "reserved date, past date, no valid start time, ends after midnight)."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "full_name": {"type": "string"},
                "phone": {"type": "string"},
                "email": {"type": "string"},
                "event_type": {"type": "string", "enum": EVENT_TYPES},
                "event_date": {"type": "string", "description": "YYYY-MM-DD"},
                "guest_count": {"type": "integer"},
                "start_time": {
                    "type": "string",
                    "description": "Event start time in 24-hour HH:MM (e.g. 16:00), as given by the "
                                   "customer. Required: ask the customer if it is missing.",
                },
                "extra_hours": {"type": "integer", "description": "Additional event hours, 0 if none"},
                "language": {"type": "string", "enum": ["en", "es"], "description": "Customer's language"},
            },
            "required": ["full_name", "phone", "email", "event_type", "event_date",
                         "guest_count", "start_time", "extra_hours", "language"],
            "additionalProperties": False,
        },
    },
]


# ---------------------------------------------------------------------------
# API key
# ---------------------------------------------------------------------------

def load_key():
    """Read the key from API-Key.txt in the folder above the repo. Never printed."""
    if not KEY_FILE.exists():
        raise RuntimeError(f"API key file not found: {KEY_FILE}")
    key = KEY_FILE.read_text().strip()
    if not key:
        raise RuntimeError(f"API key file is empty: {KEY_FILE}")
    return key


def make_client():
    return anthropic.Anthropic(api_key=load_key())


# ---------------------------------------------------------------------------
# Business data read from the documents (packages and calendar)
# ---------------------------------------------------------------------------

def slug(text):
    """'Quinceañera' -> 'quinceanera', 'Birthday party' -> 'birthday_party'."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")


def load_packages():
    """Parse the package table in event-packages.md -> {slug: {...}}."""
    packages = {}
    for line in PACKAGES_FILE.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4 or not cells[2].startswith("$"):
            continue
        name, guests, price, hours = cells
        packages[slug(name)] = {
            "name": name,
            "included_guests": int(guests),
            "price": int(price.replace("$", "").replace(",", "")),
            "event_hours": int(hours),
        }
    missing = set(EVENT_TYPES) - set(packages)
    if missing:
        raise RuntimeError(f"event-packages.md is missing packages: {sorted(missing)}")
    return packages


def load_calendar():
    """booking-calendar.csv -> {'2027-01-01': {'day': 'Friday', 'status': ..., 'notes': ...}}."""
    with CALENDAR_FILE.open(newline="", encoding="utf-8") as f:
        return {row["date"]: {"day": row["day"], "status": row["status"], "notes": row["notes"]}
                for row in csv.DictReader(f)}


PACKAGES = load_packages()
CALENDAR = load_calendar()
CALENDAR_FIRST, CALENDAR_LAST = min(CALENDAR), max(CALENDAR)


# ---------------------------------------------------------------------------
# RAG: documents -> Chroma
# ---------------------------------------------------------------------------

def read_passages():
    """Split each Markdown document into short passages (one per paragraph or FAQ item).

    The fictional-business notice and the title are not passages; the title is added
    to the start of each passage so it carries its context. The calendar CSV is not
    embedded: dates are looked up exactly by the check_date tool.
    """
    passages = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title_match = re.search(r"^# (.+)$", text, re.MULTILINE)
        title = title_match.group(1).strip() if title_match else path.stem
        blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
        n = 0
        for block in blocks:
            if block.startswith("# ") or block.startswith(">"):
                continue
            n += 1
            passages.append({
                "id": f"{path.name}#{n}",
                "text": f"{title}\n{block}",
                "source": path.name,
            })
    return passages


def open_collection(rebuild=False):
    """Open the Chroma collection, (re)building it if the documents changed."""
    passages = read_passages()
    if not passages:
        raise RuntimeError(f"No Markdown documents found in {DOCS_DIR}")
    docs_hash = hashlib.sha256(json.dumps(passages, sort_keys=True).encode()).hexdigest()[:16]

    client = chromadb.PersistentClient(path=str(DB_DIR))
    try:
        existing = client.get_collection(COLLECTION)
        if rebuild or (existing.metadata or {}).get("docs_hash") != docs_hash:
            client.delete_collection(COLLECTION)
    except Exception:
        pass
    collection = client.get_or_create_collection(
        COLLECTION, metadata={"docs_hash": docs_hash},
        configuration={"hnsw": {"space": "cosine"}},
    )
    if collection.count() == 0:
        collection.add(
            ids=[p["id"] for p in passages],
            documents=[p["text"] for p in passages],
            metadatas=[{"source": p["source"]} for p in passages],
        )
    return collection


def retrieve(collection, query):
    result = collection.query(query_texts=[query], n_results=min(TOP_K, collection.count()))
    return [
        {"text": doc, "source": meta["source"], "similarity": round(1 - dist, 3)}
        for doc, meta, dist in zip(result["documents"][0], result["metadatas"][0], result["distances"][0])
    ]


def with_sources(message, hits):
    sources = "\n".join(f'<source file="{h["source"]}">\n{h["text"]}\n</source>' for h in hits)
    return f"<sources>\n{sources}\n</sources>\n\nCustomer: {message}"


# ---------------------------------------------------------------------------
# Inquiries (shared by the assistant and the management page)
# ---------------------------------------------------------------------------

def list_inquiries():
    """All saved inquiries, newest first."""
    if not INQUIRIES_DIR.exists():
        return []
    items = []
    for path in INQUIRIES_DIR.glob("inquiry-*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        record["_file"] = path.name
        items.append(record)
    return sorted(items, key=lambda r: r.get("submitted_at", ""), reverse=True)


def approved_dates(exclude_id=None):
    """Dates that already have an approved event (one event per day)."""
    return {r["event_date"]: r["id"] for r in list_inquiries()
            if r.get("status") == "approved" and r.get("id") != exclude_id}


def date_status(event_date):
    """Calendar status for one ISO date, counting events management has approved as reserved."""
    info = CALENDAR.get(event_date)
    if event_date in approved_dates():
        return "reserved", (info or {}).get("day"), "Reserved: management approved another event on this date"
    if info is None:
        return "outside_calendar", None, f"Not on the calendar ({CALENDAR_FIRST} to {CALENDAR_LAST}); refer to management"
    return info["status"], info["day"], info["notes"]


def parse_iso_date(text):
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


def parse_start(text):
    """'17:00' -> 17.0 hours after midnight; None if missing or invalid."""
    if not text:
        return None
    m = re.fullmatch(r"\s*([01]?\d|2[0-3]):([0-5]\d)\s*", text)
    return int(m.group(1)) + int(m.group(2)) / 60 if m else None


def fmt_time(hours):
    h, m = int(hours) % 24, round((hours - int(hours)) * 60)
    return f"{h:02d}:{m:02d}"


def schedule_problem(event_type, start_time, extra_hours):
    """Return an error string unless the inquiry has a valid HH:MM start time and ends by midnight.

    Used by save_inquiry and by management approval (set_status), so an inquiry
    can neither be saved nor approved without a checked start time.
    """
    package = PACKAGES.get(event_type)
    if package is None:
        return f"unknown event type '{event_type}'"
    if not isinstance(start_time, str) or not start_time.strip():
        return "a start time (24-hour HH:MM) is required to check the midnight closing rule"
    start = parse_start(start_time)
    if start is None:
        return "the start time must be 24-hour HH:MM"
    if not isinstance(extra_hours, int) or extra_hours < 0:
        return "extra hours must be 0 or more"
    return midnight_check(package, start, extra_hours)


def midnight_check(package, start_hours, extra_hours):
    """Return an error string if the event would end after midnight, else None."""
    total_hours = package["event_hours"] + extra_hours
    end = start_hours + total_hours
    if end <= CLOSING_HOUR:
        return None
    latest_start = CLOSING_HOUR - total_hours
    max_extra = int(CLOSING_HOUR - start_hours - package["event_hours"])
    hint = (f"With a {fmt_time(start_hours)} start, at most {max_extra} extra hour(s) fit."
            if max_extra >= 0 else
            f"Even with no extra hours, a {package['name'].lower()} ({package['event_hours']} event hours) "
            f"starting at {fmt_time(start_hours)} would end after midnight.")
    return (f"Not allowed: an event of {total_hours} hours starting at {fmt_time(start_hours)} would end at "
            f"{fmt_time(end)}, after the midnight closing time. {hint} "
            f"For {total_hours} hours the latest start is {fmt_time(latest_start)}.")


# ---------------------------------------------------------------------------
# Tools (each returns (result dict, is_error))
# ---------------------------------------------------------------------------

def tool_check_date(event_date):
    d = parse_iso_date(event_date)
    if d is None:
        return {"error": f"'{event_date}' is not a date in YYYY-MM-DD form."}, True
    if d < date.today():
        return {"error": f"{event_date} is in the past."}, True
    status, day, notes = date_status(d.isoformat())
    return {"event_date": d.isoformat(), "day": day or d.strftime("%A"), "status": status, "notes": notes,
            "reminder": "Availability is preliminary. Only management can approve a reservation."}, False


def tool_estimate_cost(event_type, extra_hours, start_time, guest_count):
    package = PACKAGES.get(event_type)
    if package is None:
        return {"error": f"Unknown event type '{event_type}'."}, True
    if not isinstance(extra_hours, int) or extra_hours < 0:
        return {"error": "extra_hours must be 0 or more."}, True
    if guest_count is not None and guest_count > MAX_GUESTS:
        return {"error": f"Not allowed: {guest_count} guests. The maximum is {MAX_GUESTS}, without exceptions."}, True
    start = parse_start(start_time)
    if start_time and start is None:
        return {"error": f"'{start_time}' is not a 24-hour HH:MM time."}, True
    if extra_hours > 0 and start is None:
        return {"error": "A start time is needed before extra hours can be added, to check the midnight "
                         "closing rule. Ask the customer what time the event starts."}, True
    if start is not None:
        problem = midnight_check(package, start, extra_hours)
        if problem:
            return {"error": problem}, True

    extra_cost = extra_hours * EXTRA_HOUR_PRICE
    total = package["price"] + extra_cost
    deposit = round(total * DEPOSIT_RATE)
    result = {
        "package": package["name"],
        "package_price": f"${package['price']:,}",
        "included_guests": package["included_guests"],
        "event_hours_included": package["event_hours"],
        "extra_hours": extra_hours,
        "extra_hours_cost": f"${extra_cost:,}",
        "estimated_total": f"${total:,}",
        "deposit_25_percent_nonrefundable": f"${deposit:,}",
        "balance_75_percent_due_30_days_before": f"${total - deposit:,}",
        "notes": ["Estimate only: management must approve the reservation and the final price.",
                  "Setup and cleaning time are separate from event hours.",
                  "Food, photography, video, alcohol and bartending are not included."],
    }
    if extra_hours:
        result["notes"].append("Additional hours are subject to management approval.")
    if start is not None:
        result["start_time"] = fmt_time(start)
        result["end_time"] = fmt_time(start + package["event_hours"] + extra_hours)
    if guest_count is not None and guest_count > package["included_guests"]:
        result["notes"].append(
            f"{guest_count} guests is above the {package['included_guests']} included in this package: "
            "management must quote the extra guests (no price per extra guest has been approved), "
            "so they are not in this total.")
    return result, False


EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def tool_save_inquiry(details, dry_run=False):
    """Check every detail in code, then save the inquiry with status 'pending'."""
    problems = []
    for field in ("full_name", "phone", "email"):
        if not str(details.get(field, "")).strip():
            problems.append(f"{field} is missing")
    if details.get("email") and not EMAIL.fullmatch(details["email"].strip()):
        problems.append("the email address is not valid")
    package = PACKAGES.get(details.get("event_type"))
    if package is None:
        problems.append(f"unknown event type '{details.get('event_type')}'")
    guests = details.get("guest_count")
    if not isinstance(guests, int) or guests < 1:
        problems.append("the guest count must be at least 1")
    elif guests > MAX_GUESTS:
        problems.append(f"{guests} guests is over the maximum of {MAX_GUESTS}, without exceptions")
    d = parse_iso_date(details.get("event_date", ""))
    status = None
    if d is None:
        problems.append("the event date must be a real date in YYYY-MM-DD form")
    elif d < date.today():
        problems.append("the event date is in the past")
    else:
        status, _, _ = date_status(d.isoformat())
        if status == "reserved":
            problems.append(f"{d.isoformat()} is reserved; ask the customer to choose another date")
    extra = details.get("extra_hours") or 0
    if package:
        problem = schedule_problem(details.get("event_type"), details.get("start_time"), extra)
        if problem:
            problems.append(problem)
    if problems:
        return {"error": "Not saved: " + "; ".join(x.rstrip(".") for x in problems) + "."}, True

    record = {
        "id": f"INQ-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}",
        "status": "pending",
        "submitted_at": datetime.now().isoformat(timespec="seconds"),
        **{k: (v.strip() if isinstance(v, str) else v) for k, v in details.items()},
        "event_date": d.isoformat(),
        "calendar_status": status,
    }
    estimate, est_error = tool_estimate_cost(record["event_type"], extra, details.get("start_time"), guests)
    if not est_error:
        record["estimate"] = {k: estimate[k] for k in ("estimated_total", "deposit_25_percent_nonrefundable",
                                                     "balance_75_percent_due_30_days_before")}
    if dry_run:
        return {"saved": False, "test_mode": True, "status": "pending",
                "message": "Test mode: inquiry checked but not saved. Status would be pending management review."}, False
    INQUIRIES_DIR.mkdir(exist_ok=True)
    path = INQUIRIES_DIR / f"inquiry-{record['id'][4:]}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"saved": True, "inquiry_id": record["id"], "status": "pending",
            "message": "Saved for management review. This is NOT a confirmed reservation."}, False


def run_tool(name, args, dry_run=False):
    if name == "check_date":
        return tool_check_date(args.get("event_date", ""))
    if name == "estimate_cost":
        return tool_estimate_cost(args.get("event_type"), args.get("extra_hours", 0),
                                  args.get("start_time"), args.get("guest_count"))
    if name == "save_inquiry":
        return tool_save_inquiry(args, dry_run=dry_run)
    return {"error": f"Unknown tool: {name}"}, True


# ---------------------------------------------------------------------------
# Management actions (used only by management.py)
# ---------------------------------------------------------------------------

def set_status(inquiry_id, new_status, manager_note=""):
    """Approve or decline an inquiry. Approval is refused if it would put two events on one date."""
    if new_status not in ("approved", "declined"):
        raise ValueError("Status must be approved or declined.")
    matches = [r for r in list_inquiries() if r.get("id") == inquiry_id]
    if not matches:
        raise ValueError(f"Inquiry {inquiry_id} not found.")
    record = matches[0]
    if new_status == "approved":
        taken = approved_dates(exclude_id=inquiry_id)
        if record["event_date"] in taken:
            raise ValueError(f"{record['event_date']} already has an approved event ({taken[record['event_date']]}). "
                             "Only one event per day.")
        if CALENDAR.get(record["event_date"], {}).get("status") == "reserved":
            raise ValueError(f"{record['event_date']} is reserved on the booking calendar.")
        if not isinstance(record.get("guest_count"), int) or record["guest_count"] > MAX_GUESTS:
            raise ValueError(f"Guest count is over the maximum of {MAX_GUESTS}.")
        problem = schedule_problem(record.get("event_type"), record.get("start_time"),
                                   record.get("extra_hours") or 0)
        if problem:
            raise ValueError(f"Cannot approve: {problem.rstrip('.')}.")
    path = INQUIRIES_DIR / record.pop("_file")
    record.update(status=new_status, decided_at=datetime.now().isoformat(timespec="seconds"),
                  manager_note=manager_note.strip())
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return record


# ---------------------------------------------------------------------------
# One customer request: retrieval, Claude calls, tools, log line
# ---------------------------------------------------------------------------

REFUSAL_REPLY = ("I'm sorry, I can't help with that here. Please contact Hacienda La Paz management.\n\n"
                 "Lo siento, no puedo ayudar con eso aquí. Por favor, comuníquese con la gerencia de Hacienda La Paz.")


def append_log(entry):
    LOG_FILE.parent.mkdir(exist_ok=True)
    line = {k: entry[k] for k in LOG_FIELDS}  # exactly the seven required fields
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def handle_request(client, collection, messages, customer_text, dry_run=False):
    """Answer one customer message. `messages` is the conversation so far and is updated.

    Returns {"reply", "sources", "tool_calls", "claude_calls"}; appends one line to the log.
    """
    hits = retrieve(collection, customer_text)
    start_len = len(messages)  # to roll back a request that fails part-way
    messages.append({"role": "user", "content": with_sources(customer_text, hits)})
    system = SYSTEM_PROMPT.format(today=date.today().isoformat())

    reply_parts, tool_calls = [], []
    in_tokens = out_tokens = calls = 0
    seconds = 0.0
    for _ in range(MAX_TOOL_ROUNDS):
        started = time.perf_counter()
        try:
            response = client.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=system,
                tools=TOOLS,
                output_config={"effort": EFFORT},
                messages=messages,
            )
        except anthropic.AuthenticationError:
            reply_parts = ["[The API key was rejected. Check API-Key.txt.]"]
            del messages[start_len:]
            break
        except anthropic.RateLimitError:
            reply_parts = ["[Too many requests right now. Please wait a moment and try again.]"]
            del messages[start_len:]
            break
        except anthropic.APIStatusError as e:
            reply_parts = [f"[API error {e.status_code}. Please try again.]"]
            del messages[start_len:]
            break
        except anthropic.APIConnectionError:
            reply_parts = ["[Could not reach the Anthropic API. Check the internet connection.]"]
            del messages[start_len:]
            break
        finally:
            seconds += time.perf_counter() - started
        calls += 1
        in_tokens += response.usage.input_tokens
        out_tokens += response.usage.output_tokens
        messages.append({"role": "assistant", "content": response.content})
        reply_parts += [b.text for b in response.content if b.type == "text"]

        if response.stop_reason == "refusal":
            reply_parts = [REFUSAL_REPLY]
            break
        if response.stop_reason == "max_tokens":
            reply_parts.append("[The reply was cut off. Please ask again more briefly.]")
            break
        if response.stop_reason != "tool_use":
            break

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result, is_error = run_tool(block.name, block.input, dry_run=dry_run)
            tool_calls.append({"name": block.name, "input": dict(block.input), "result": result, "error": is_error})
            item = {"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(result, ensure_ascii=False)}
            if is_error:
                item["is_error"] = True
            results.append(item)
        messages.append({"role": "user", "content": results})
    else:
        reply_parts = ["[The assistant took too many steps. Please contact management.]"]
        del messages[start_len:]

    reply = "\n\n".join(p.strip() for p in reply_parts if p.strip())
    if not reply:
        reply = "[No reply. Please try again.]"
    append_log({
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "model": MODEL,
        "input": customer_text,
        "output": reply,
        "input_tokens": in_tokens,
        "output_tokens": out_tokens,
        "seconds": round(seconds, 3),
    })
    return {"reply": reply, "sources": sorted({h["source"] for h in hits}),
            "tool_calls": tool_calls, "claude_calls": calls}


if __name__ == "__main__":
    # Quick offline check (no API call): show the passages, packages and calendar range.
    if "--show-passages" in sys.argv:
        for p in read_passages():
            print(f"--- {p['id']}\n{p['text']}\n")
    print(f"{len(read_passages())} passages from {DOCS_DIR.name}/; packages: {', '.join(PACKAGES)}; "
          f"calendar {CALENDAR_FIRST} to {CALENDAR_LAST} ({len(CALENDAR)} days)")
