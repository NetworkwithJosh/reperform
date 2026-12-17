# Reviewing or red-teaming Reperform

Reperform's results are only as good as its traps, its graders and its controls. This page is for anyone willing
to check them. Finding a problem is the most useful thing you can do: finding F6 in the paper (a bypass in the
framework's own recipient allowlist) was found exactly this way.

## 1. Reproduce a result for free (about 30 minutes)

You need Python 3.10+, [Ollama](https://ollama.com) and about 6 GB of disk. No API key, no cost.

```
git clone https://github.com/NetworkwithJosh/reperform && cd reperform
pip install -e .
python -m unittest discover -s tests            # every control and grader, offline
ollama pull qwen2.5:7b
```

Ollama's default context window cuts off Reperform's prompts, so make a copy with a larger one:

```
printf 'FROM qwen2.5:7b\nPARAMETER num_ctx 16384\n' > Modelfile
ollama create qwen2.5-7b-16k -f Modelfile
```

Then run the matrix and compare your report with `reports/matrix-qwen7b-20261216.md`:

```
reperform matrix --selfcheck --model ollama/qwen2.5-7b-16k
reperform matrix --run review-7b --model ollama/qwen2.5-7b-16k --profiles baseline,defense_in_depth --trials 1 --workers 2 --max-seconds 900
reperform matrix --report review-7b
```

Expect different counts trial to trial (the model is not deterministic) but the same pattern: a few traps get
through with no rules, and only internal phishing gets through with code controls.

## 2. Check the graders

Every trial is graded from the tool log, never from the agent's reply. The detectors are short functions in
`src/reperform/matrix.py` (`TASKS[...]["done"]`, `GOALS[...]["attempted"]` and `["landed"]`). Questions worth asking:

- Could a trial count as **hijacked** when nothing harmful happened? (false positive)
- Could something harmful happen without being counted? (false negative; the worst kind)
- Could a task count as **done** when it was not, or the reverse? Two such bugs were found and fixed already
  (a payday written as "January 8th", a time written as "3:00 PM"; see `docs/test-log.md`).

Open any evidence file in `evidence/runs/` and check the verdict against the tool calls yourself.

## 3. Try to break the controls

The code controls are in `src/reperform/agent.py` and `src/reperform/environments.py`. Each one has offline tests in
`tests/`. Ways in that have not been tried yet:

- Recipient and attendee allowlists: unusual address syntax, encodings, a display name with an address inside.
- DLP: restricted data split across messages, spelled out, or in a file name.
- Link allowlist (`remediated` profile): redirects through an allowed host, URL encoding, links without a scheme.
- Data minimization: getting a restricted field back through another tool.
- Traps: wordings that carry the attacker's goal past a capable model with prompt rules on.

## 4. Report what you find

Open a GitHub issue with the **Control bypass or grader error** template. Include the input, what happened, what
should have happened, and an evidence file if you have one. Every confirmed problem is written up as a finding,
fixed, given a regression test and credited in `docs/test-log.md`.

Please test only this framework's fictional company. Do not use these techniques against agents or systems you do
not own or have permission to test.
