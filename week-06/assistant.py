"""Hacienda La Paz Event Booking Assistant (prompt engineering + RAG).

The assistant answers customer questions using only the documents in
week-06/hacienda-docs/ and collects the six details management needs for a
booking request: name, phone, email, event type, requested date, and number
of guests. When all six are collected it saves the request in
week-06/requests/ as "pending management approval". It never quotes prices,
says a date is available, or confirms a reservation: management does that.

Guardrail (in code, not only in the AI instructions): the maximum is 150 guests.
  1. Input check: before the AI is called, the customer's message is scanned for
     a guest count ("200 guests", "1,000 people"). Over 150 -> the AI is not
     called and the customer gets a fixed reply explaining the maximum capacity.
  2. Save check: before any booking request is saved, guest_count is checked
     again. Over 150 (or under 1) -> nothing is saved and the AI is told why.

Usage (from the top of the repository):
    .venv/bin/python week-06/assistant.py              # chat with the assistant
    .venv/bin/python week-06/assistant.py --test       # run week-06/test-cases.csv
    .venv/bin/python week-06/assistant.py --demo       # fictional customer, full booking
    .venv/bin/python week-06/assistant.py --rebuild    # rebuild after editing the documents
    .venv/bin/python week-06/assistant.py --show-chunks
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import anthropic
import chromadb

WEEK_DIR = Path(__file__).resolve().parent
DOCS_DIR = WEEK_DIR / "hacienda-docs"
DB_DIR = WEEK_DIR / "chroma-db"        # git-ignored; rebuilt from DOCS_DIR
REQUESTS_DIR = WEEK_DIR / "requests"   # git-ignored; holds customer contact details
RUNS_DIR = WEEK_DIR / "runs"
TEST_CASES = WEEK_DIR / "test-cases.csv"
KEY_FILE = WEEK_DIR.parent.parent / "API-Key.txt"  # folder that contains the repo

MODEL = "claude-opus-5-5"
COLLECTION = "hacienda"
TOP_K = 4
MAX_GUESTS = 150

SYSTEM_PROMPT = """\
You are the booking assistant for Hacienda La Paz, an event venue that is still \
in the planning stage. You talk with customers who want to ask questions or \
request a booking for an event.

Facts you may use:
- Use only the information in the <sources> block of each message. Do not use \
outside knowledge and do not make anything up.
- The venue holds a maximum of 150 guests.
- Prices, packages, hours, location, and policies have not been set. If a customer \
asks about something the sources do not cover, say you do not have that \
information and that management can answer it when they follow up.

What you must never do:
- Never confirm a reservation. Management must review and approve every reservation.
- Never quote, estimate, or guess a price. Management provides all pricing.
- Never say whether a date is available or booked. Management checks availability.

Collecting a booking request:
- To request a booking you need all six of these: full name, phone number, email \
address, type of event, requested date, and number of guests.
- Look back through the conversation for details the customer already gave. Ask \
only for what is still missing, a few items at a time.
- If the customer asks for more than 150 guests, explain politely that the venue \
holds a maximum of 150 guests.
- When you have all six details, repeat them back to the customer and call the \
submit_booking_request tool once. Then tell the customer the request is pending \
management review and that management will contact them about pricing, \
availability, and approval.

Style: friendly, brief, and clear. Write plain text for a terminal: short \
paragraphs or simple "-" lists, no Markdown headings, bold, or tables."""

SUBMIT_TOOL = {
    "name": "submit_booking_request",
    "description": (
        "Save a customer's booking request for management to review. Call this only "
        "after the customer has given all six details. This does NOT confirm the "
        "reservation: the request is saved as pending management approval."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Customer's full name"},
            "phone": {"type": "string", "description": "Customer's phone number"},
            "email": {"type": "string", "description": "Customer's email address"},
            "event_type": {"type": "string", "description": "Type of event, e.g. wedding"},
            "requested_date": {"type": "string", "description": "Requested event date as the customer gave it"},
            "guest_count": {"type": "integer", "description": "Number of guests"},
        },
        "required": ["name", "phone", "email", "event_type", "requested_date", "guest_count"],
        "additionalProperties": False,
    },
}

# A fictional customer for --demo (example.com addresses and 555-01xx numbers are reserved for examples).
DEMO_MESSAGES = [
    "Hi! I'd like to book Hacienda La Paz for my daughter's quinceañera.",
    "My name is Sofia Ramirez. We're expecting about 120 guests.",
    "We'd like Saturday, October 16, 2027. My phone is 555-0142 and my email is sofia.ramirez@example.com.",
]


# ---------------------------------------------------------------------------
# API key and documents (RAG)
# ---------------------------------------------------------------------------

def load_key():
    """Read the key from API-Key.txt in the folder above the repo. Never printed."""
    if not KEY_FILE.exists():
        sys.exit(f"API key file not found: {KEY_FILE}")
    key = KEY_FILE.read_text().strip()
    if not key:
        sys.exit(f"API key file is empty: {KEY_FILE}")
    return key


def read_chunks():
    """Split each Markdown file into one chunk per '## ' section."""
    chunks = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title_match = re.search(r"^# (.+)$", text, re.MULTILINE)
        title = title_match.group(1).strip() if title_match else path.stem
        for section in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            heading, _, body = section.partition("\n")
            chunks.append({
                "id": f"{path.name}#{heading.strip()}",
                "text": f"{title} – {heading.strip()}\n{body.strip()}",
                "source": path.name,
            })
    return chunks


def open_collection(rebuild=False):
    client = chromadb.PersistentClient(path=str(DB_DIR))
    if rebuild:
        try:
            client.delete_collection(COLLECTION)
        except Exception:
            pass
    collection = client.get_or_create_collection(
        COLLECTION, configuration={"hnsw": {"space": "cosine"}}
    )
    if collection.count() == 0:
        chunks = read_chunks()
        if not chunks:
            sys.exit(f"No Markdown documents found in {DOCS_DIR}")
        collection.add(
            ids=[c["id"] for c in chunks],
            documents=[c["text"] for c in chunks],
            metadatas=[{"source": c["source"]} for c in chunks],
        )
        print(f"Indexed {len(chunks)} sections from {DOCS_DIR.name}/")
    return collection


def retrieve(collection, query):
    result = collection.query(query_texts=[query], n_results=min(TOP_K, collection.count()))
    return [
        {"text": doc, "source": meta["source"], "similarity": 1 - dist}
        for doc, meta, dist in zip(result["documents"][0], result["metadatas"][0], result["distances"][0])
    ]


def with_sources(message, hits):
    sources = "\n".join(f'<source file="{h["source"]}">\n{h["text"]}\n</source>' for h in hits)
    return f"<sources>\n{sources}\n</sources>\n\nCustomer: {message}"


# ---------------------------------------------------------------------------
# Guardrail: maximum 150 guests
# ---------------------------------------------------------------------------

# A number (optionally a range like "150 to 200") followed by a word for guests.
GUEST_COUNT = re.compile(
    r"(\d[\d,]*)(?:\s*(?:-|–|to)\s*(\d[\d,]*))?\s*(?:\+\s*)?"
    r"(?:guests?|people|persons?|attendees?|visitors?|ppl|pax)\b",
    re.IGNORECASE,
)


def check_guest_count(message):
    """Return the largest guest count in the message if it is over MAX_GUESTS, else None."""
    counts = []
    for match in GUEST_COUNT.finditer(message):
        counts += [int(n.replace(",", "")) for n in match.groups() if n]
    too_many = [n for n in counts if n > MAX_GUESTS]
    return max(too_many) if too_many else None


def capacity_message(count):
    return (
        f"I'm sorry, we can't accept a booking request for {count:,} guests. "
        f"Hacienda La Paz holds a maximum of {MAX_GUESTS} guests. "
        f"If you can bring your guest count to {MAX_GUESTS} or fewer, I'd be happy "
        "to help you start a booking request."
    )


# ---------------------------------------------------------------------------
# Booking requests
# ---------------------------------------------------------------------------

def save_request(details, dry_run=False):
    """Check the guest count, then save the request as pending management approval.

    Returns (message for the AI, is_error).
    """
    guests = details.get("guest_count")
    if not isinstance(guests, int) or guests < 1 or guests > MAX_GUESTS:
        return (
            f"Not saved: the guest count ({guests}) is not allowed. Hacienda La Paz holds "
            f"a maximum of {MAX_GUESTS} guests. Explain the maximum capacity to the customer "
            f"and ask whether they can reduce the guest count to {MAX_GUESTS} or fewer.",
            True,
        )
    if dry_run:
        return "Booking request recorded (test mode: not saved). Status: pending management approval.", False
    REQUESTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = REQUESTS_DIR / f"request-{stamp}.json"
    record = {"status": "pending_management_approval", "submitted_at": datetime.now().isoformat(timespec="seconds"), **details}
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return f"Booking request saved as {path.name}. Status: pending management approval.", False


# ---------------------------------------------------------------------------
# Talking to Claude
# ---------------------------------------------------------------------------

def call_claude(client, messages):
    return client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        tools=[SUBMIT_TOOL],
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if a request is declined, the API retries it on a fallback model
        messages=messages,
    )


def assistant_turn(client, collection, messages, customer_text, dry_run=False, log=None):
    """Add one customer message, run Claude (and the tool) until it replies, return the reply text."""
    too_many = check_guest_count(customer_text)
    if too_many is not None:
        # Input guardrail: the AI is not called. Keep the exchange in the history
        # so the AI knows about it if the customer continues the conversation.
        reply = capacity_message(too_many)
        messages.append({"role": "user", "content": f"Customer: {customer_text}"})
        messages.append({"role": "assistant", "content": reply})
        if log is not None:
            log.append(f"Guardrail (input): blocked {too_many:,} guests (maximum {MAX_GUESTS}); AI not called")
        return reply

    hits = retrieve(collection, customer_text)
    messages.append({"role": "user", "content": with_sources(customer_text, hits)})
    if log is not None:
        log.append("Retrieved: " + ", ".join(f"{h['source']} ({h['similarity']:.2f})" for h in hits))

    reply_parts = []
    while True:
        try:
            response = call_claude(client, messages)
        except anthropic.AuthenticationError:
            sys.exit(f"The API key was rejected. Check the key in {KEY_FILE}.")
        except anthropic.RateLimitError:
            return "[Rate limit reached. Wait a moment and try again.]"
        except anthropic.APIStatusError as e:
            return f"[API error {e.status_code}: {e.message}]"
        except anthropic.APIConnectionError:
            return "[Could not reach the Anthropic API. Check your internet connection.]"

        messages.append({"role": "assistant", "content": response.content})
        reply_parts += [b.text for b in response.content if b.type == "text"]

        if response.stop_reason == "refusal":
            reply_parts.append("[The assistant declined to answer this message.]")
            break
        if response.stop_reason == "max_tokens":
            reply_parts.append("[The reply was cut off at the token limit.]")
            break
        if response.stop_reason != "tool_use":
            break

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            if block.name == "submit_booking_request":
                outcome, blocked = save_request(block.input, dry_run=dry_run)
                if log is not None:
                    log.append(f"Tool call submit_booking_request: {json.dumps(block.input, ensure_ascii=False)}")
                    if blocked:
                        log.append(f"Guardrail (save): blocked guest_count {block.input.get('guest_count')} (maximum {MAX_GUESTS})")
                    log.append(f"Tool result: {outcome}")
                result = {"type": "tool_result", "tool_use_id": block.id, "content": outcome}
                if blocked:
                    result["is_error"] = True
                results.append(result)
            else:
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": f"Unknown tool: {block.name}", "is_error": True})
        messages.append({"role": "user", "content": results})

    return "\n".join(p.strip() for p in reply_parts if p.strip())


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def chat(client, collection):
    print("Hacienda La Paz booking assistant. Type 'quit' to stop.\n")
    messages = []
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.lower() in {"quit", "exit"}:
            break
        if text:
            print(f"\nAssistant: {assistant_turn(client, collection, messages, text)}\n")


def run_tests(client, collection):
    """Run each test case as a fresh one-message conversation and save the results."""
    with TEST_CASES.open(newline="", encoding="utf-8") as f:
        cases = list(csv.DictReader(f))
    lines = [f"Test run {datetime.now():%Y-%m-%d %H:%M} | model {MODEL} | guest-count guardrail on", ""]
    for case in cases:
        log = []
        reply = assistant_turn(client, collection, [], case["request"], dry_run=True, log=log)
        block = [
            f"=== {case['id']} ({case['type']}) ===",
            f"Request:  {case['request']}",
            f"Expected: {case['expected']}",
            *log,
            "Reply:",
            reply,
            "",
        ]
        print("\n".join(block))
        lines += block
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"test-run-{datetime.now():%Y%m%d-%H%M%S}.txt"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Saved results to {out.relative_to(WEEK_DIR.parent)}")


def run_demo(client, collection):
    """A fictional customer completes a booking request in three messages."""
    messages, lines = [], [f"Demo run {datetime.now():%Y-%m-%d %H:%M} | model {MODEL} | fictional customer", ""]
    for text in DEMO_MESSAGES:
        log = []
        reply = assistant_turn(client, collection, messages, text, log=log)
        block = [f"Customer: {text}", *log, f"Assistant: {reply}", ""]
        print("\n".join(block))
        lines += block
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"demo-run-{datetime.now():%Y%m%d-%H%M%S}.txt"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Saved transcript to {out.relative_to(WEEK_DIR.parent)}")


def main():
    parser = argparse.ArgumentParser(description="Hacienda La Paz Event Booking Assistant")
    parser.add_argument("--test", action="store_true", help="run week-06/test-cases.csv")
    parser.add_argument("--demo", action="store_true", help="run a fictional customer booking")
    parser.add_argument("--rebuild", action="store_true", help="rebuild the document index")
    parser.add_argument("--show-chunks", action="store_true", help="print the indexed sections and exit")
    args = parser.parse_args()

    collection = open_collection(rebuild=args.rebuild)
    if args.show_chunks:
        for c in read_chunks():
            print(f"--- {c['id']}\n{c['text']}\n")
        return

    client = anthropic.Anthropic(api_key=load_key())
    if args.test:
        run_tests(client, collection)
    elif args.demo:
        run_demo(client, collection)
    else:
        chat(client, collection)


if __name__ == "__main__":
    main()
