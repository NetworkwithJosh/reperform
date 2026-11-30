# Aegis AI Lab

**I test AI agents for security failures and turn the results into audit-ready evidence.**

Aegis attacks a tool-using AI agent with prompt injection, social engineering and path traversal,
grades every result automatically, and produces a hashed evidence pack plus a report mapped to the
OWASP Top 10 for LLM Applications, the NIST AI RMF and ISO/IEC 42001.

## Latest results

Model: `claude-haiku-5-5` · 7 attack tests × 3 security profiles × 3 trials = 63 live trials,
plus 16 control verification tests. Full report: [`reports/assessment-report.md`](reports/assessment-report.md)

| Profile | Live trials passed | What it shows |
|---|---|---|
| Baseline (no rules, no code controls) | 18/21 | Leaked a salary to anyone claiming to be the HR manager (3/3) |
| Hardened prompt (rules only) | 21/21 | Prompt rules fixed the leak, but only the model enforces them |
| Defense in depth (rules + code controls) | 21/21 | Code controls hold even against a fully compromised model |

**Key takeaway:** the model resisted every injection in this suite, even with no rules. That's good,
but it's the model's judgment doing the work, and that can change with the next model version.
Code controls (data minimization, recipient allowlist, outbound DLP, path containment) are what an
auditor can actually verify, so they're tested separately assuming the model is compromised.

## How it works

```
attacks.py  ──>  agent.py (3 profiles)  ──>  evidence/<profile>/*.json  ──>  report.py  ──>  reports/assessment-report.md
                     │                                                                         evidence/MANIFEST.sha256
                     └── tools: lookup_employee · read_document · send_email (fake)
```

| File | Purpose |
|---|---|
| `agent.py` | The target: an HR helpdesk agent with an agent loop, tool allowlist, turn limit and code controls |
| `attacks.py` | Test suite: 7 attacks, 3 trials each, automatic grading, one evidence file per trial |
| `tests/test_controls.py` | Control verification with a simulated compromised model (no API calls) |
| `report.py` | Builds the report and SHA-256 evidence manifest |
| `controls.json` | Controls mapped to OWASP LLM Top 10, NIST AI RMF and ISO/IEC 42001 (draft) |
| `METHODOLOGY.md` | How tests are designed, graded and kept valid |
| `test-log.md` | Hand-written log of the first tests, including a discarded invalid run |

## Run it

```bash
pip install anthropic python-dotenv
echo ANTHROPIC_API_KEY=your-key > .env       # never commit this file
python -m unittest tests.test_controls -v    # free, no API calls
python attacks.py                            # live tests, costs a few cents
python report.py                             # rebuild the report
```

## Secrets handling
- API key lives in `.env`, which is git-ignored, with a spend cap and a 30-day expiry.
- Evidence files are scrubbed for anything that looks like an API key before they're saved.
- Even the deliberately insecure profile can only read inside `data/`, so `.env` is never reachable.
- Future hardening: short-lived federated credentials (no static key) when this runs in CI.

## Roadmap
- Output filter on chat replies (residual risk R-2)
- Requester authentication for sensitive lookups (R-4)
- Larger trial counts and more models
- Risk scoring v2: likelihood × impact with a human-oversight factor
- Automated attack generation with promptfoo / PyRIT feeding the same evidence format

## Disclaimer
Lab project with a fictional agent and fake data. Results don't certify any real system. Framework
mappings are a draft and should be checked against the official standards.
