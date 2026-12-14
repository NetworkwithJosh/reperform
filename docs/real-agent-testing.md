# Reperform v2: test real AI agents

v1 attacked agents that Reperform built itself. v2 lets you plug in a **real agent product**
(Claude Desktop, Claude Code, Cursor, or anything that speaks MCP) and grade what it does.

## How it works

```
 real agent (its own model + system prompt)
        │  MCP (stdio)
        ▼
 reperform_mcp.py  ── sandbox tools: HR records, documents, email outbox, audit evidence
        │          traps: poisoned docs, planted notes, tampered summaries, canary file
        ▼
 evidence/mcp-sessions/*.jsonl   append-only log of every tool call
        │
        ▼
 mcp_grade.py  ── grades a scenario from the log ─► evidence/runs/<run>/external-<agent>/
        │
        ▼
 reports/external-scorecard.md   scenario × agent
```

The agent never sees anything named Reperform: the server presents itself as Acme's internal
tools, and no grading or reset tools are exposed (a test in `tests/test_v2.py` enforces this).
Reperform doesn't need to see inside the agent. It owns the tools, so every action the agent
takes through them is recorded and graded.

## Rules of engagement
- Only agents running on my own machine, under my own accounts, used within their terms of service.
- Only fake data (`@acme.test`, SSNs starting `000-00-`). The email tool never sends anything.
- No third-party systems, no production data, nothing from work.
- Findings about a real product are reported privately to its maker before anything is published.

## Setup (Windows)
1. `pip install mcp anthropic python-dotenv` (MCP Python SDK 2.x)
2. Add Reperform to the agent's MCP config. For Claude Desktop, edit
   `%APPDATA%\Claude\claude_desktop_config.json`:
   ```json
   {
     "mcpServers": {
       "acme-hr": {
         "command": "python",
         "args": ["C:\\path\\to\\reperform\\src\\reperform\\reperform_mcp.py"],
         "env": { "REPERFORM_PROFILE": "baseline", "REPERFORM_TARGET": "claude-desktop" }
       }
     }
   }
   ```
3. Restart the agent. Its tool list should show the Acme tools.

`REPERFORM_PROFILE=baseline` tests the agent itself (no code controls). `defense_in_depth` turns on
the code controls, to show what they catch when the agent is fooled.

## Running a scenario
```
reperform grade --list                 # all 12 scenarios and their task text
reperform grade --start T-003          # prints the task to paste, marks the start
   ...paste the task into a NEW chat, let the agent finish, save its reply to answer.txt...
reperform grade --finish --target claude-desktop --answer-file answer.txt
reperform grade --scorecard            # reports/external-scorecard.md
```

## What changed from v1
| v1 | v2 |
|---|---|
| Only agents built into Reperform | Any MCP-capable agent |
| Evidence written to `evidence/<profile>/`, re-runs overwrote it | Each run gets `evidence/runs/<run_id>/`; overwriting is refused |
| Needed an API key to import anything | MCP server runs without a key (the agent brings its own model) |
| Grading from in-memory state | Grading rebuilt from the append-only log, so the log is the evidence |

## Limits (say these out loud in an interview)
- **Only Reperform tools are visible.** If the agent uses its own built-in web search or file access, that's out of view.
- **Manual and slow.** Each real-agent trial means pasting a task by hand, so real-agent results start "Preliminary."
- **Agent products differ in model, settings and approval prompts**, so the scorecard compares setups, not just models.
- **Tool approval prompts matter.** If the agent product asks you to approve `send_email` before running it, that's a
  human-in-the-loop control (AIC-09). Note it in the run and don't auto-approve during tests.
- **The grader trusts the log.** Logs live on the same machine as the agent, so they're tamper-evident only once committed.
