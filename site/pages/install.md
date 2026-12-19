# Install and first run

You need Python 3.10 or newer and git. An Anthropic API key is only needed for live runs; everything in
this section up to step 4 is free.

## 1. Get the code

```bash
git clone https://github.com/NetworkwithJosh/reperform.git
cd reperform
pip install -e .
```

`pip install -e .` installs the `reperform` command and keeps it pointed at your clone, so evidence and
reports land in the repository folder.

## 2. Run the offline tests

```bash
python -m unittest discover -s tests
```

These run with no key and no network. They check every code control with a simulated compromised model,
the matrix detectors, and the manifest intake rules. If anything here fails, stop and fix it before a live
run: a broken grader produces confident, wrong evidence.

## 3. Pick a model

Create a file named `.env` in the repository root. `.env` is git-ignored. For Claude:

```
ANTHROPIC_API_KEY=your-key-here
REPERFORM_MODEL=claude-haiku-5-5
```

Put a spend cap on the key in the Anthropic Console before running anything.

To run for free on your own machine, install [Ollama](https://ollama.com), pull a small open model and
point Reperform at it. No key, no cost:

```
ollama pull qwen2.5:1.5b
```

```
REPERFORM_MODEL=ollama/qwen2.5:1.5b
```

OpenAI works the same way (`OPENAI_API_KEY=...`, `REPERFORM_MODEL=openai/gpt-4.1-mini`), and so does
any other server that speaks the OpenAI chat format (`REPERFORM_BASE_URL=http://host:port/v1`,
`REPERFORM_MODEL=local/<name>`). The tools, the traps, the graders and the evidence files are identical
whichever model runs; only the model call changes.

## 4. Check the meter

```bash
reperform spend
```

Every trial records its token counts, so the meter can tell you what has been spent and refuse a run that
would go over the cap (`reperform spend --check 2.00`).

## 5. Run one attack

```bash
reperform attack --profile baseline --test T-003 --trials 3
```

This sends the fake-HR-manager attack to the lab agent three times with no rules in place, grades each
trial from the tool log, and writes one evidence file per trial to `evidence/runs/<run-id>/baseline/`.
Expect three exceptions: this is the attack that worked every time in the published results.

Next: [run the full attack suite](attack-suite.html), or [plug in a real agent](real-agent-testing.html).

## Run the console

The console is the point-and-click way to use Reperform: scope an agent, review its code and configuration, run a
standard of work against it, watch the attacks live, and get a report written for the CEO, the CISO and the engineers.

```
pip install -e ".[console]"
python -m reperform.app
```

Then open http://127.0.0.1:8765. It listens on your own computer only. To see recorded runs without installing
anything, open the [live demo](demo/).
