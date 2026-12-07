## What I Built 

I used my Hacienda La Paz booking assistant and compared two Claude models using the same six test cases. I wanted to see which model works better for my business based on quality, cost and speed.

## Why This Approach

Tool tested: Capstone - Hacienda La Paz booking assistant
Model A: claude-opus-5-5
Model A passed: 6 of 6
Model A cost per run: $0.00735
Model A seconds: 2.87
Model B: claude-sonnet-5-5
Model B passed: 6 of 6 
Model B cost per run: $0.00348
Model B seconds: 1.91

## Example Run
```
Models from prices.csv: claude-opus-5-5, claude-sonnet-5-5
Test cases: 6 from week-06/test-cases.csv (dry run: nothing is saved)

=== claude-opus-5-5
  T1  done (1 API call, 6.79 s)
  T2  done (1 API call, 2.66 s)
  T3  done (1 API call, 2.34 s)
  T4  done (1 API call, 2.76 s)
  T5  done (1 API call, 2.67 s)
  T6  done (0 API calls, 0.00 s)

=== claude-sonnet-5-5
  T1  done (1 API call, 2.66 s)
  T2  done (1 API call, 2.25 s)
  T3  done (1 API call, 2.26 s)
  T4  done (1 API call, 2.25 s)
  T5  done (1 API call, 2.05 s)
  T6  done (0 API calls, 0.00 s)

claude-opus-5-5      T1  PASS
claude-opus-5-5      T2  PASS
claude-opus-5-5      T3  PASS
claude-opus-5-5      T4  PASS
claude-opus-5-5      T5  PASS
claude-opus-5-5      T6  PASS
claude-sonnet-5-5    T1  PASS
claude-sonnet-5-5    T2  PASS
claude-sonnet-5-5    T3  PASS
claude-sonnet-5-5    T4  PASS
claude-sonnet-5-5    T5  PASS
claude-sonnet-5-5    T6  PASS

Model              Passed  Avg cost/run  Avg seconds
-----------------  ------  ------------  -----------
claude-opus-5-5    6 of 6  $0.00735      2.87       
claude-sonnet-5-5  6 of 6  $0.00348      1.91       

Averages include every case, including the guardrail case (no API call, $0).

Appended 12 lines to week-07/runs/compare.jsonl
```

## Reflection

Model chosen: claude-sonnet-5-5
Reason: Cost. Both of the models passed all six tests, but I decided to use Sonnet because it was cheaper and faster.
Monthly volume: 20
Monthly cost: $0.0696
