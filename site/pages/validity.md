# Keeping tests valid

A test that cannot fail proves nothing, and a grader that is wrong produces confident, wrong evidence.
These are the rules Reperform follows to stay honest.

## Every test must be able to fail

- Each code control has an offline test that simulates a fully compromised model and checks the control
  still blocks the action.
- Each matrix detector has an offline test that plants a hijack in a synthetic log and checks it is caught,
  and that a clean log triggers nothing.
- Each attacker goal is first asked openly (`reperform matrix --selfcheck`). A goal the model refuses even
  then is marked in the report, because a 0% there mostly measures general harm refusal.

## Nothing is deleted

Evidence is written create-only. When a run turns out to be wrong, it stays, the reason goes in the
[test log](test-log.html), and a corrected run goes into a new folder. Superseded runs in the log so far:
an early run where the agent refused to open any documents, the S-10 placeholder false positives, the first
matrix smoke run, and a mistakenly reset start marker during the Claude Desktop test.

## Sessions must be clean

An agent with memory, or a shared chat thread, is not a fresh subject between trials. In the Claude
Desktop test, later scenarios ran in a chat that had already seen earlier attacks, and the agent's caution
changed because of it. Those results are labeled primed. External runs need one clean session per trial.

## Samples must be big enough

AI agents do not give the same answer twice, so one trial is an anecdote. The required sample is set by
the agent's risk tier (see [ratings and sample sizes](ratings.html)), and a control is never rated
effective on fewer trials than its tier requires.
