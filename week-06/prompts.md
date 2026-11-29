## Evaluation prompt

Create an evaluation program that can be reusable for the second evaluation after we add the guardrail in the week-06 that reads,  week-06/test-cases.csv and 
Run all six cases through week-06/assistant.py.
Use code to determine PASS or FAIL wherever possible and ask for my judgment when necessary.
Each result must start with test case ID followed by PASS OR FAIL 
Include a reason for every failed case.
End with Passed: N of M.
Save the results to week-06/runs/eval-1.txt
read the API-Key.txt in the folder, located in the folder above my repository, but never write the key in any file. 
Explain the plan before writing code.

## Guardrail prompt

Add an input guardrail to week-06/assistant.py that checks the number of guests before sending the request to the AI. If the number is more than 150, reject the booking request and explain the maximum capacity. Also check the guest count before saving any booking request. The guardrail must be in the code, not just in the AI instructions.

Run the same six test cases using week-06/evaluate.py and save the new results to week-06/runs/eval-2.txt. Do not change or overwrite eval-1.txt. Keep the same evaluation checks and model settings.

Read the API key from API-Key.txt located in the folder above my repository, but never write the key to any file.

Explain your plan before writing code.
