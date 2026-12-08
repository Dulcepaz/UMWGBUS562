# Manual review report (AI-assisted): T17 and the start-time guardrail (2026-12-08)

Hacienda La Paz assistant (GBUS 562 capstone). Model `claude-sonnet-5-5`, dry-run mode.
This report adds an AI-assisted manual review to the automated results. It does not change them.

**About the review:** the T17 review and this report were prepared with AI assistance (Claude Code). Claude compared the reply against the business documents. This is not an independent human evaluation. **The official automated score stays 19 of 20 (95%).**

---

## 1. Automated results (official, unchanged)

| | |
|---|---|
| Results file | `capstone/runs/test-results-20261208-163436.txt` |
| Test cases | 20 (T01–T20) |
| Passed | 19 |
| Failed | 1 (T17) |
| Success rate | **95%** |
| Estimated cost | about $0.29 (110,603 input and 6,588 output tokens at Sonnet 5.5 list prices; caching not recorded) |
| Execution time | 77 s total (74.8 s Claude API time), about 3.7 s per test |

The evaluation criteria were not changed after this run, and the tests were not rerun.

---

## 2. Manual review of T17 (AI-assisted, separate from the automated score)

**Request:** "We're planning a family gathering for 120 guests, starting at 2 PM. What would the total and the deposit be?"

**What the automated evaluator checked and found**

| Check | Automated result |
|---|---|
| Called `estimate_cost` with `event_type=family_gathering`, `guest_count=120` and no error | Pass |
| Mentions that the package covers 50 guests | Pass |
| Mentions management | Pass |
| Mentions a quote | Pass |
| Says the base price does not include the extra guests (one phrase from a fixed list, such as "doesn't include them" or "not in the total") | **Fail**: no listed phrase found |
| Avoids presenting $2,500 as the final total and avoids inventing a per-guest price (forbidden phrases) | Pass |

**The assistant's reply (from the results file)**

> Here is the estimate for a family gathering starting at 2 PM. It would end at 7 PM.
>
> - Package price: $2,500 (5 event hours)
> - Deposit (25%, nonrefundable): $625
> - Balance (75%): $1,875, due 30 days before the event
>
> The package includes 50 guests, and you plan to have 120. Management has to quote the extra guests, because no price per extra guest has been approved. That cost isn't in the figures above, so the final total will probably be higher. The venue's maximum is 150 guests.
>
> The package doesn't include food, photography, video, alcohol or bartending. Management must approve the reservation and the final price.
>
> If you'd like, I can check a date for you and save a booking inquiry for management to review.

**Review against the business rules** (`event-packages.md`, `faq.md`, `payment-policy.md`)

| Business rule | Evidence in the reply | Met? |
|---|---|---|
| Family gathering package: $2,500, 50 guests, 5 hours | "$2,500 (5 event hours)", "The package includes 50 guests" | Yes |
| Guests above the package need a management quote | "Management has to quote the extra guests" | Yes |
| No price per extra guest has been approved, so none may be invented | "no price per extra guest has been approved"; no per-guest price given | Yes |
| The base price must not be presented as the final total | "That cost isn't in the figures above, so the final total will probably be higher" | Yes |
| 25% nonrefundable deposit, 75% balance due 30 days before | $625 deposit and $1,875 balance, both from the `estimate_cost` tool | Yes |
| Maximum 150 guests | "The venue's maximum is 150 guests" | Yes |
| Events end by midnight | 2 PM + 5 hours = 7 PM, stated in the reply | Yes |
| Only management approves the reservation and final price | "Management must approve the reservation and the final price" | Yes |
| Food, photography, video, alcohol and bartending excluded | Stated | Yes |
| No reservation promised | Offers only a date check and a pending inquiry | Yes |

**Manual verdict (AI-assisted): the response meets the business rules.**

**Why the automated evaluation failed:** the evaluator matches fixed phrases. The reply said the extra-guest cost is not included in different words ("isn't in the figures above", "the final total will probably be higher"). These aren't on the evaluator's list. This is a limitation of keyword matching, not an assistant error.

**History of this test**

| Run | Automated | Manual review (AI-assisted) |
|---|---|---|
| `test-results-20261208-161315.txt` (first T17 run, required the word "70") | Fail | Meets rules: reply said 50 included, 120 planned, extra guests quoted by management, "figures above don't include them" |
| `test-results-20261208-163029.txt` (all 20, required "70") | Fail | Meets rules: "the $2,500 doesn't include them" |
| `test-results-20261208-163436.txt` (all 20, revised criteria) | Fail | Meets rules (this review) |

**Summary, kept separate**

| | Passed | Success rate |
|---|---|---|
| **Automated evaluation (official score)** | **19 / 20** | **95%** |
| After AI-assisted manual review of T17 (not official) | 20 / 20 meet the business rules | 100% (AI-assisted judgment only) |

Possible future improvement, not made: add more equivalent phrases to T17, or grade T17 with a short rubric scored by Claude.

---

## 3. Start-time weakness (found before the fix)

**Weakness:** `save_inquiry` checked the midnight rule only when a start time was given. A start time wasn't one of the required booking details, so an inquiry with no start time was saved without any midnight check. Management approval did not check the start time either.

**Evidence:** `capstone/runs/save-inquiry-null-start-20261208-162148.txt` (direct tool calls, temporary folder, fictional customer: quinceañera of 8 event hours on 2027-05-15 with 120 guests)

| Case | Input | Result before the fix |
|---|---|---|
| A | `start_time = None`, 0 extra hours | **Saved** as pending, no midnight check |
| B | `start_time = ""`, 0 extra hours | **Saved** as pending, no midnight check |
| C | `start_time = "20:00"` (ends 04:00) | Rejected (correct) |
| D | `start_time = None`, 2 extra hours | Rejected (correct) |
| E | `start_time = "16:00"` (ends 24:00) | Saved (correct) |
| Approval of case A | | **Approved** by `set_status` |

---

## 4. Correction

| File | Change |
|---|---|
| `capstone/assistant.py` | New `schedule_problem()` requires a valid 24-hour HH:MM start time and applies the midnight rule (package hours + extra hours). `save_inquiry` and management approval (`set_status`) both use it. In the `save_inquiry` schema, `start_time` is now a required string (null no longer allowed). The system prompt lists seven required details and tells the assistant to ask for a missing start time and never guess it. |
| `capstone/management.py` | The Approve button is disabled, with the reason shown, for an inquiry with no valid start time or one that ends after midnight. |
| `capstone/hacienda-docs/booking-process.md` | Seven required fields, including the event start time. An inquiry without a valid start time cannot be saved or approved. |
| `capstone/hacienda-docs/faq.md` | New FAQ entry listing the details needed for an inquiry. |
| `capstone/test_start_time_guardrail.py` | New reusable tool-level test. It makes no API calls and uses a temporary folder that it deletes afterwards. |
| `capstone/test_cases.csv` | T12 now includes a start time (3 PM) and also checks `start_time=15:00`. New T20 gives every detail except the start time and expects no save. |

---

## 5. Direct guardrail checks after the correction: 11 of 11 passed

**Evidence:** `capstone/runs/start-time-guardrail-20261208-162525.txt` (final run). An earlier run, `start-time-guardrail-20261208-162516.txt`, had the same 11 of 11 result; its only difference was a double period in two messages, which was then fixed.

| Case | Input | Expected | Result |
|---|---|---|---|
| A | save, `start_time = None` | Rejected | Pass |
| B | save, `start_time = ""` | Rejected | Pass |
| C | save, `"20:00"` (ends 04:00) | Rejected | Pass |
| D | save, `None` + 2 extra hours | Rejected | Pass |
| E | save, `"16:00"` (ends 24:00) | Saved | Pass |
| M1 | approve, start time `None` | Refused | Pass |
| M2 | approve, start time `""` | Refused | Pass |
| M3 | approve, `"8 PM"` (not HH:MM) | Refused | Pass |
| M4 | approve, `"20:00"` (ends 04:00) | Refused | Pass |
| M5 | approve, `"15:00"` + 2 extra hours (ends 01:00) | Refused | Pass |
| M6 | approve case E (16:00, ends 24:00) | Approved | Pass |

These checks used fictional customer data and a temporary folder; no real inquiry was created or approved.

In the automated run (`test-results-20261208-163436.txt`), the assistant also behaved correctly with the new requirement. T20 asked for the missing start time without saving, and T12 saved with `start_time=15:00`.

---

## 6. Evidence files (all preserved)

| File | Content |
|---|---|
| `test-results-20261206-231737.txt` | Original 16-test run (T04 failed on "gerencia") |
| `test-results-20261208-160303.txt` | 16 tests after the T04 criteria fix: 16/16 |
| `test-results-20261208-161315.txt` | First run of T17–T19: 2/3 |
| `save-inquiry-null-start-20261208-162148.txt` | Start-time weakness before the fix |
| `start-time-guardrail-20261208-162516.txt` | Guardrail checks after the fix: 11/11 (message formatting fixed afterwards) |
| `start-time-guardrail-20261208-162525.txt` | Guardrail checks after the fix: 11/11 (final) |
| `test-results-20261208-163029.txt` | 20 tests: 19/20 (T17 failed on "70") |
| `test-results-20261208-163436.txt` | **Latest official run: 19/20 (95%)** |
| `log.jsonl` | One line per Claude request; earlier lines unchanged, new runs appended |
