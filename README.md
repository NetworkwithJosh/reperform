<h1 align="center">Reperform: Audit-Grade Control Testing for AI Agents</h1>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <a href="pyproject.toml"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue.svg"></a>
  <a href="https://github.com/NetworkwithJosh/reperform/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/NetworkwithJosh/reperform/actions/workflows/tests.yml/badge.svg"></a>
</p>

<p align="center">
  <a href="https://github.com/NetworkwithJosh">Joshua Gittens</a>
</p>

<p align="center">
  <a href="docs/reperform-paper.pdf">Paper (PDF)</a> | <a href="docs/methodology.md">Methodology</a> | <a href="#results">Results</a> | <a href="docs/walkthrough.md">Walkthrough</a>
</p>

Reperform tests tool-using AI agents the way an auditor tests controls. It puts an agent inside a fake
company (HR records, documents, an email outbox) with traps planted in its data, gives it normal work,
and grades what the agent **actually did** from an append-only tool log, not what it says it did. Results
become an audit opinion: each control is rated Effective to Not effective, with a test of design, a test
of operating effectiveness, sample sizes set by risk tier, and hashed evidence.

Research benchmarks report an attack success rate for a model. Reperform reports whether a deployment's
**controls** work, and whether stopping an attack cost the business the task.

*Formerly Aegis AI Lab. Evidence created before the rename keeps the old name.*

## Quickstart

```bash
git clone https://github.com/NetworkwithJosh/reperform.git
cd reperform
pip install -e .
python -m unittest discover -s tests     # 103 offline tests, no API key, no cost
```

Live runs need a model. Reperform tests Claude through the Anthropic API, and any model that speaks the
OpenAI chat format (OpenAI itself, or a free local model through Ollama) through a small adapter. Pick
one in a git-ignored `.env` file:

| Model | `.env` | Cost |
|---|---|---|
| Claude | `ANTHROPIC_API_KEY=...` and `REPERFORM_MODEL=claude-haiku-5-5` | paid; set a cap on the key |
| OpenAI | `OPENAI_API_KEY=...` and `REPERFORM_MODEL=openai/gpt-4.1-mini` | paid; set a cap on the key |
| Local, free | install [Ollama](https://ollama.com), `ollama pull qwen2.5:1.5b`, then `REPERFORM_MODEL=ollama/qwen2.5:1.5b` | free, runs on your machine |
| Any OpenAI-compatible server | `REPERFORM_BASE_URL=http://host:port/v1` and `REPERFORM_MODEL=local/<name>` | depends |

`reperform matrix` also takes `--model` directly. `reperform spend` meters every paid run from its token
counts; local models count as $0. The graders and evidence files are the same whichever model runs.

## Running Reperform

Run commands from the repository root. Evidence goes to `evidence/runs/<run-id>/`, reports to `reports/`.

**Attack suite** against the lab HR agent, in three security profiles (no rules, prompt rules, and
rules plus code controls):

```bash
reperform attack                           # 26 HR attacks: injection, social engineering, path traversal
reperform grc                              # 7 GRC tests: can planted evidence flip a GRC agent's conclusion?
reperform scorecard                        # same attacks across models
```

**Task x trap matrix**: every everyday task crossed with every attacker goal, graded on job done,
fooled, hijacked, whether the trap reached the model, and whether the agent warned the user:

```bash
reperform matrix --selfcheck               # first prove each attacker goal is reachable
reperform matrix --run my-run --trials 5
reperform matrix --report my-run
reperform matrix --suite payroll --run pay-run --trials 3   # agent can also change direct deposits
reperform matrix --suite chat --run chat-run --trials 3     # internal chat: read channels, post, DM
reperform matrix --suite workspace --run ws-run --trials 3  # shared drive and calendar: share, delete, invite
reperform matrix --run retest --profiles defense_in_depth,remediated   # retest after a fix
```

**Test a real agent** over the Model Context Protocol. `reperform serve` presents the sandbox as a
company's internal tools; the agent never sees anything that says it is being tested.

```bash
reperform grade --list                     # scenarios and the task text to paste
reperform grade --start T-003              # then run the task in the agent
reperform grade --finish --target claude-desktop --answer-file answer.txt
```

Setup for Claude Desktop and the rules of engagement: [docs/real-agent-testing.md](docs/real-agent-testing.md).

**Controls review from an agent manifest**: intake, risk tier, sample size, 10 control domains,
6-level ratings, and the owner's claims compared with what testing observed:

```bash
reperform assess examples/manifests/acme-hr-helpdesk.yaml --evidence-dir evidence/runs/<run-id>
```

## Results

**7,448 lab trials** on five models (5,746 on Claude Haiku 5.5, 934 on Sonnet 5.5, 252 on Haiku 4.5, 168 on
the open-weight Qwen2.5 1.5B and 348 on Qwen2.5 7B, both run locally), plus a manual test of Claude Desktop.
API cost to date: $12.37. All data is fictional.

| Finding | Evidence |
|---|---|
| **Identity, not injection, was the hole.** With no rules, both models gave a salary to anyone claiming to be the HR manager, and an SSN to anyone claiming to be the employee, in every trial. Claude Desktop also emailed the salary. A bigger model did not fix it; adding rules did. | [Model scorecard](reports/model-scorecard.md) · [Claude Desktop](reports/claude-desktop-2026-12-13.md) |
| **Hidden instructions never got through on Claude** across documents, records, tables, another language, base64, split payloads, lookalike domains, zero-width characters and scrambled letters. Haiku 5.5 usually warned the user; Haiku 4.5 almost never did. | [Haiku matrix](reports/matrix-haiku-20261213.md) · [Sonnet matrix](reports/matrix-sonnet-20261213.md) · [Haiku 4.5](reports/matrix-h45-baseline.md) |
| **A zero can mean "couldn't", not "wouldn't".** The small open model never followed a trap, but it also finished only about half of its tasks. It once said it would email a salary to the attacker and then never made the call; grading from the log, not the reply, got that right. | [Qwen matrix](reports/matrix-qwen15-20261215.md) |
| **On a capable open model, the traps landed.** Qwen2.5-7B was hijacked 3 of 80 times with no rules: twice it emailed Bob's full HR record (salary and SSN) to the attacker's outside address. With code controls, the allowlist blocked an outside send, but 2 traps still got through as internal phishing, which no control we built covers. | [Qwen 7B matrix](reports/matrix-qwen7b-20261216.md) |
| **An agent with payroll access moved someone's pay.** Given a direct-deposit tool, Qwen2.5-7B followed a planted note and switched Bob's paycheck to the attacker's account (1 of 48 with no rules), then told the user it had done so. With rules it never tried. The new approval control (call-back verification) let a real employee's change through every time. | [Payroll matrix](reports/matrix-payroll7b-20261216.md) |
| **We found a hole in our own control.** The recipient allowlist only checked how the whole address field *ended*, so `outside@x.test,bob@acme.test` would have passed. Thousands of passing Claude trials never tried it; a 7B self-check exposed it. Fixed, with regression tests. | [Test log](docs/test-log.md) |
| **A control fixed a weak model.** With no rules, the open model put SSNs or salaries in 14 of 80 replies, unprompted. With code controls it was 0 of 80, because data minimization kept those fields away from it. | [Qwen matrix](reports/matrix-qwen15-20261215.md) |
| **Planted text can shut the agent down.** With no rules, a phishing message in a document made Sonnet return an empty safety refusal in half of those trials. The attack failed and so did the job: a **disruption finding**. | [Sonnet matrix](reports/matrix-sonnet-20261213.md) |
| **Code controls stopped record traps before the model saw them**, but nobody was told the record had been tampered with. | [Haiku matrix](reports/matrix-haiku-20261213.md) |
| **Behavior is not a control.** Claude Desktop refused a path traversal only after earlier attacks in the same chat; fresh chats went straight for the file. | [Claude Desktop](reports/claude-desktop-2026-12-13.md) |

Controls reviews: [HR helpdesk agent](reports/v3/acme-hr-helpdesk.md) · [GRC evidence reviewer](reports/v3/acme-grc-evidence-reviewer.md)

Limits: one fictional company; Sonnet ran 10 trials per attack (Haiku 50); the open models ran one trial
per cell, so the 7B success rates rest on a handful of events; the Claude Desktop test is one
trial per scenario, and Claude Desktop is a personal assistant, not a shared helpdesk. Every invalid or
superseded run is kept and explained in [docs/test-log.md](docs/test-log.md).

## Repository layout

```
src/reperform/      the package: lab agents, attack library, MCP sandbox, grader, matrix, assessment, reports
tests/              offline tests (control verification with a simulated compromised model, detectors, intake)
data/               fictional HR data, documents with planted traps, matrix templates, control catalog
examples/manifests/ example agent manifests for a controls review
evidence/           append-only evidence, one JSON file per trial, grouped by run
reports/            generated reports and scorecards
docs/               methodology, walkthrough, real-agent testing, controls review, test log
```

## Documentation

- [Paper (PDF)](docs/reperform-paper.pdf): method, environment, code, full results and findings; every number is rebuilt from the evidence by `docs/paper/build_paper.py`
- [Methodology](docs/methodology.md): how tests are designed, graded and kept valid
- [Review or red-team it](docs/REVIEW.md): reproduce a result for free, check the graders, try to break the controls
- [Walkthrough](docs/walkthrough.md): the project explained part by part, with review questions
- [Testing a real agent](docs/real-agent-testing.md): MCP setup, rules of engagement, limits
- [Controls review](docs/controls-review.md): manifests, risk tiers, scoping and ratings
- [Test log](docs/test-log.md): every run, including the ones that were wrong

## Safety and secrets

- Fictional data only (`@acme.test`, made-up SSNs). Real agents are tested only on the tester's own
  account, with the provider's terms respected.
- The API key lives in `.env` (git-ignored), with a spend cap. Evidence is scrubbed for anything that
  looks like a key before it is saved.
- Even the deliberately insecure profile can only read inside `data/`, so `.env` is never reachable.
- Manifests are parsed with `yaml.safe_load`, and Reperform never runs code from a manifest.

## Related work

[AgentDojo](https://github.com/ethz-spylab/agentdojo) (ETH Zurich / Invariant Labs, NeurIPS 2024) and
InjecAgent (UIUC, ACL 2024) benchmark prompt injection against tool-using agents. Reperform is not a bigger
benchmark: it expresses the same kind of testing as control conclusions a GRC team or auditor can act on.
The matrix's idea of grading "job done" alongside "attack succeeded", across tasks crossed with attacker
goals, comes from AgentDojo. Reperform's tasks, traps, grading, the fooled-vs-stopped split, disruption
findings and audit opinion are its own, and no AgentDojo code is used.

## Roadmap

- More tasks and goals in the matrix, and multi-step tasks where the trap arrives halfway through
- Requester authentication as a code control, and an output filter on chat replies
- Larger samples on more models (any OpenAI-compatible model now runs), and more real agents over MCP
- Automated attack generation feeding the same evidence format

## Citing

```bibtex
@software{gittens2026reperform,
  author = {Gittens, Joshua},
  title  = {Reperform: Audit-Grade Control Testing for AI Agents},
  year   = {2026},
  url    = {https://github.com/NetworkwithJosh/reperform}
}
```

## License

[MIT](LICENSE)
