# Capstone – Hacienda La Paz Event Booking Assistant

## What It Does

This is a chat assistant for **Hacienda La Paz**, a made-up ranch-style event venue (GBUS 562 capstone). Customers can write in English or Spanish. They can ask about event packages, prices, open dates, venue rules and payments, and get clear answers taken from the venue's own documents. The assistant checks the calendar, works out the estimated cost and deposit, and collects seven booking details: name, phone, email, event type, date, number of guests and start time. Then it saves the request as pending. It never confirms a booking by itself. Managers use a separate page to review each request and approve or decline it.

> All business information, calendar data and customer details are fictional. Use only made-up names and contact details.

## Course techniques

- **Prompt engineering:** the system prompt sets the role, the business rules and the seven booking details to collect. Replies are in the customer's language.
- **RAG:** the Markdown documents in `hacienda-docs/` are split into passages and stored in a local Chroma database (`chroma-db/`, git-ignored, rebuilt automatically when the documents change). The closest passages are sent to Claude with each message.
- **Tool use:** three tools run in code, so their results are exact:
  - `check_date` looks up a date in the booking calendar (January–June 2027).
  - `estimate_cost` calculates the package price, extra hours, the 25% deposit and the balance, and checks the midnight rule.
  - `save_inquiry` checks every detail and saves the inquiry as **pending** for management.
- **Model:** `claude-sonnet-5-5`, chosen in [Week 7](../week-07/writeup.md).

## Files

| File | Purpose |
|---|---|
| `assistant.py` | Core logic: prompt, RAG, tools, guardrails, logging. Shared by the pages and the tests. |
| `app.py` | Customer chat page (Streamlit) |
| `management.py` | Management page (Streamlit, local only): approve or decline inquiries |
| `hacienda-docs/` | Business documents and `booking-calendar.csv` |
| `run_tests.py` / `test_cases.csv` | Automated evaluation: 20 test cases (T01–T20) |
| `test_start_time_guardrail.py` | Direct guardrail test of saving and approval (no API calls) |
| `runs/` | Test results, `log.jsonl` (one line per Claude request) and the manual review report |
| `proposal.md` | Original project proposal |

## How to Run

Run from the top of the repository. The Anthropic API key is read at run time from `API-Key.txt` in the folder above the repository; it is never stored in the repository.

```bash
# Create the virtual environment (Python 3.13)
python3.13 -m venv .venv

# Install the requirements
.venv/bin/python -m pip install -r capstone/requirements.txt

# Customer page
.venv/bin/streamlit run capstone/app.py --server.address 127.0.0.1 --server.port 8501

# Management page (separate app, this computer only)
.venv/bin/streamlit run capstone/management.py --server.address 127.0.0.1 --server.port 8502
```

## Business rules and code guardrails

**Booking details (seven, all required to save an inquiry):** full name, phone number, email address, event type, event date, guest count and **event start time**. If the start time is missing, the assistant asks for it and does not save.

The following guardrails are enforced in code, not only by the prompt:

| Rule | Where it is enforced |
|---|---|
| Maximum 150 guests, without exceptions | `estimate_cost`, `save_inquiry`, management approval |
| Events end by midnight (package hours + extra hours from the start time) | `estimate_cost`, `save_inquiry`, management approval |
| A valid 24-hour start time is required to save or approve an inquiry | `save_inquiry`, management approval (added 2026-12-08) |
| Reserved dates cannot be requested | `save_inquiry`, management approval |
| Every inquiry is saved as pending; the assistant never confirms | `save_inquiry`, system prompt |
| Only one approved event per day | management approval |
| Only management can approve | only `management.py` calls `set_status` |

## Testing

```bash
# Automated evaluation: 20 test cases through Claude, dry run (no inquiries saved)
.venv/bin/python capstone/run_tests.py              # all tests
.venv/bin/python capstone/run_tests.py T17 T20      # selected tests
.venv/bin/python capstone/run_tests.py --check      # check test_cases.csv only, no API calls

# Direct guardrail test: 11 checks of saving and approval, no API calls,
# temporary folder deleted afterwards
.venv/bin/python capstone/test_start_time_guardrail.py
```

The automated tests check the tool calls (name, arguments, error or success) and required or forbidden phrases in the reply. Each run saves a timestamped results file in `runs/`.

## Results (2026-12-08)

### Automated evaluation (official score)

| | |
|---|---|
| Test cases | 20 (13 English, 7 Spanish) |
| Passed | 19 |
| Failed | 1 (T17) |
| **Success rate** | **95%** |
| Cost of one full run | about $0.29 (about $0.014 per test) |
| Time of one full run | 77 s (about 3.7 s per test) |
| Results file | [`runs/test-results-20261208-163436.txt`](runs/test-results-20261208-163436.txt) |

Costs are estimated from the token counts in `log.jsonl` at Sonnet 5.5 list prices; prompt caching is not recorded.

### AI-assisted manual review (separate from the official score)

T17 asks for a price for 120 guests on a family gathering package that includes 50. The automated check failed because the reply did not use one of the listed phrases. An AI-assisted review (Claude Code) compared the reply with the business documents and found it met every rule: 50 guests included, extra guests need a management quote, no invented per-guest price, and the $2,500 package price was not presented as the final total. This is not an independent human evaluation and **does not change the official 95% score**. See [`runs/manual-review-20261208.md`](runs/manual-review-20261208.md).

### Direct guardrail checks

11 of 11 passed ([`runs/start-time-guardrail-20261208-162525.txt`](runs/start-time-guardrail-20261208-162525.txt)): 5 save cases and 6 approval cases, using fictional data and a temporary folder.

## Improvements made during testing (2026-12-08)

1. **T04 criteria:** the test now accepts "administración" as well as "gerencia" (both mean management). Result: 16 of 16 on the original tests.
2. **New tests T17–T19:** extra guests over the package, a package that alone runs past midnight, and a customer who claims a manager already approved the booking.
3. **Start-time weakness found:** `save_inquiry` skipped the midnight check when no start time was given, and management could approve such an inquiry ([evidence](runs/save-inquiry-null-start-20261208-162148.txt)).
4. **Fix:** a valid start time is now required to save or approve an inquiry, and the midnight rule is checked in both places. The system prompt, the tool schema, `booking-process.md` and `faq.md` were updated, and the management page disables Approve with the reason.
5. **Tests updated:** T12 now includes a start time, and new T20 checks that the assistant asks for a missing start time without saving.

## Known limitations

- **Keyword checks:** the automated evaluation matches fixed phrases, so a correct reply worded differently can fail (as in T17). A rubric graded by a model would be more reliable for open-ended replies.
- **Extra-guest note not saved:** a saved inquiry keeps the estimated total but not the note that extra guests need a management quote. The management page shows its own warning, but the saved record does not.
- **Dry runs:** automated tests never write inquiry files; saving and approval are covered only by the direct guardrail test.
- **Prototype:** the management page has no login and runs only on the local computer.

## Demo

![Customer chat page: the assistant answers a question about a family gathering for 40 guests](demo.png)

[Watch the Hacienda La Paz AI Event Booking Assistant Demo](Demo.mov)
