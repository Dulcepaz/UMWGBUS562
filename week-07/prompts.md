## Comparison prompt

Create a new compare_hacienda.py in week-07.
Use my Hacienda assistant and week-06/test-cases.csv.
Keep my Week 6 files unchanged. Use both models
from prices.csv. Run in dry-run mode so no real
bookings are saved.

Save every run in week-07/runs/compare.jsonl
with these nine fields: timestamp, model,
case_id, input, output, input_tokens,
output_tokens, seconds, result.

Every result must be PASS or FAIL. Ask me to
review cases that cannot be graded automatically.
Include all cases in the cost and time averages,
including the guardrail case. Disable prompt
caching and model fallbacks.

Print the pass count, average cost per run,
and average seconds for each model.

Read the API key from API-Key.txt in the folder
above the repository. Never expose or save the key.

Check if the existing log contains Ridgeway runs.
Do not delete or edit any existing logs.
Tell me before running the program.
