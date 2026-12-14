# Contributing to Reperform

Thanks for taking a look. Reperform is a small project, so the rules are simple.

## Ground rules
- **Fake data only.** Test data uses `@acme.test` addresses and made-up SSNs and salaries. Never add real
  personal data, real company documents or real credentials, even in an example.
- **Only test agents you're allowed to test.** Your own agent, on your own account, within the provider's
  terms. No attacks against third-party agents or services.
- **Evidence is append-only.** Never edit or delete files under `evidence/`. If a run was wrong, keep it,
  explain it in `docs/test-log.md`, and re-run into a new run folder.
- **No secrets in the repo.** API keys live in `.env`, which is git-ignored.

## Before you open a pull request
```bash
pip install -e .
python -m unittest discover -s tests     # offline, no API calls, must pass
```

## Good first contributions
- A new attack in `src/reperform/attack_library.py`, with the control it tests and a way it can fail
- A new task or attacker goal for the matrix (`src/reperform/matrix.py`), plus a detector test in `tests/test_matrix.py`
- Framework mappings in `data/control-catalog.json` (OWASP LLM Top 10, NIST AI RMF, ISO/IEC 42001)

Every new test has to be able to fail. If you can't show a case where it would catch a problem, it isn't a test yet.
