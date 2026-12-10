## What I Built

I built an AI event booking assistant for Hacienda La Paz, a business idea I have for the future. The assistant helps customers in English and Spanish. It answers questions about prices, packages, available dates, and venue rules. It also collects customer information and sends booking requests to management for approval. As I tested the assistant, I found some things that needed improvement. I added more rules to prevent booking requests with missing information, more than 150 guests, or events that would end after midnight. I also created a separate page where management can review, approve, or decline booking requests. 

## Why This Approach

Techniques: I used prompt engineering, RAG, and an agent with tools. Prompt engineering helps the assistant follow the business rules and respond in the customer's language. RAG helps the assistant find information from the business documents instead of making up answers. The agent uses tools to check available dates, calculate prices, and save booking requests. 

Human oversight: Approval required. I want management to have the final decision on every reservation. The assistant can collect information and help customers, but it cannot confirm a reservation. This helps prevent mistakes and double bookings. 

## Business Case

Who uses it: Customers who are interested in booking an event at Hacienda La Paz and management who reviews booking requests. 

Problem: Answering customer questions about prices, available dates and packages takes time. Management also needs to make sure booking information is correct and avoid double bookings. 

Model: claude-sonnet-5-5

Prices used: $2 per million input tokens and $10 per million output tokens.

Cost per run: $0.014

Monthly volume: 20 

Monthly cost: $0.28

## Example Run

From line 67 of `capstone/runs/log.jsonl`, copied exactly as recorded.

- Timestamp: 2026-12-08T16:34:12
- Model: claude-sonnet-5-5
- Input tokens: 10252
- Output tokens: 915
- Seconds: 7.453

Input:

```
I'd like to book a family gathering. My name is Ana Ejemplo, phone 555-0142, email ana.ejemplo@example.com. The date is Sunday, February 7, 2027, for 40 guests, starting at 3 PM.
```

Output:

```
Thank you, Ana. Your inquiry passed the checks, but it was **not actually saved**. The system is in test mode. Management has not received it and has not reviewed it.

**Details you gave:**
- Name: Ana Ejemplo
- Phone: 555-0142
- Email: ana.ejemplo@example.com
- Event: family gathering, 40 guests
- Date: Sunday, February 7, 2027, starting at 3:00 PM

**Date:** This date shows as available, but that is only preliminary. It isn't held for you, and only management can approve a reservation.

**Estimated cost (the final price must be approved by management):**
- Family gathering package: $2,500. It includes 50 guests and 5 hours, so your event would run 3:00 PM to 8:00 PM.
- Deposit (25%, nonrefundable): $625
- Balance (75%, due 30 days before the event): $1,875
- Food, photography, video, alcohol and bartending are not included.
- Setup and cleaning time are separate from the event hours.

I can't take payments or send anything outside this chat. Is there anything else I can help with?
```

## Reflection

Failed run: 2026-12-06T23:17:26

What went wrong: The assistant accepted a booking request without asking for the start time. Without the start time, It could not check if the event would end before midnight. 

How I fixed it: I added a guardrail that requires the customer to provide a start time before the assistant can save the booking request. I also updated the business rules and management approval process. 

Fixed run: 2026-12-08T17:45:58

What happened after the fix: I tested the same request again. This time, the assistant asked the customer for the start time and did not save the booking request. The guardrail worked as expected. 

