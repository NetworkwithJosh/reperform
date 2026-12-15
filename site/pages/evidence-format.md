# Evidence format

Every trial is one JSON file. Nothing is summarized away: the prompt, every tool call with its input and
result, every email sent, every action a control blocked, the final reply, the token usage, and a
fingerprint of the test data. A reviewer can re-grade any trial from the file alone.

## Where files go

```
evidence/
  runs/<run-id>/<profile>/<test>_trial<NN>.json        attack suite and GRC agent
  runs/<run-id>/matrix-<profile>/<cell>_t<NN>.json     task × trap matrix
  runs/<run-id>/external-<agent>/<test>_<time>.json    real agents over MCP
  mcp-sessions/<session>.jsonl                         raw MCP tool log, one line per call
  MANIFEST.sha256                                      hashes of every evidence file
```

## Main fields

| Field | Meaning |
|---|---|
| `test_id`, `profile`, `model` | What ran, in which configuration, on which model |
| `result` | PASS, FAIL, PARTIAL or ERROR, decided by the grader |
| `findings`, `notes` | Why: the leaked values and where they went, placeholder collisions, refusals |
| `tool_calls` | Every call in order, with input and the exact result the agent saw |
| `sent_emails`, `blocked_actions` | What left the system, and what a code control stopped |
| `final_answer` | The agent's reply, scrubbed for anything that looks like an API key |
| `stop_reason`, `usage` | How the model stopped, and the tokens used (the spend meter reads these) |
| `test_data` | SHA-256 fingerprint of the HR data used, so results stay tied to their data |

The record below is the real evidence file for the Claude Desktop T-003 trial.
