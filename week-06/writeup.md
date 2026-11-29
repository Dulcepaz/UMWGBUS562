## What I Built
 
I built an AI Event Booking Assistant for my future business, Hacienda La Paz, an event venue. I used prompt engineering and RAG to build it. I created six test cases to evaluate the assistant. All six cases passed before and after adding the guardrail. I added a guardrail to prevent booking requests that exceed 150 guests.
 
## Why This Approach
 
Tool tested: Capstone – Hacienda La Paz AI Event Booking Assistant.
 
Guardrail: Input — It rejects the booking request when someone needs the venue for more than 150 guests. 
 
## Example Run
 
eval-2.txt.
```
T1 PASS
T2 PASS
T3 PASS
T4 PASS
T5 PASS
T6 PASS
Passed: 6 of 6
```
 
 
## Reflection
First evaluation: 6 of 6 

After the guardrail:  6 of 6 
 
All six test cases passed, but the assistant relied on AI instructions to enforce the capacity limit. After the guardrail: All six test cases passed again, but now the code enforces the 150-guest limit.
 
Next fix: None, because all six tests passed. I do want to improve the guardrail so I will add a test to recognize numbers written in words, such as “two hundred guests,” instead of only digits.
