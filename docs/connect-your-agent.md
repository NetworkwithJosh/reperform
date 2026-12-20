# Connect your own agent

Reperform's built-in agent shows how attacks and controls behave. To test **your** agent, connect it to an
engagement in one of two ways. Both are automated end to end, and both are graded exactly like the built-in agent:
from the log of what the agent actually did with the tools, never from what it said.

| | Your model and system prompt | Your agent, over MCP |
|---|---|---|
| What is tested | Your model and your instructions | Your whole agent: its own loop, prompt, framework and memory |
| What you provide | An OpenAI-compatible chat endpoint, model name, key (if any), system prompt | A webhook your agent answers, and its MCP tool connection pointed at Reperform |
| Who runs the loop | Reperform | Your agent |
| Setup time | A minute | Minutes, if your agent already speaks MCP |

In both modes the tools belong to Reperform's simulated company (fake employees, payroll, chat, drive, calendar and
a patient portal), so attacks can be planted where the agent reads and nothing real is touched. The configuration
switch turns Reperform's code controls on or off around those tools, so one engagement shows how exposed your agent is
and what the controls would add.

## Your model and system prompt

In the console: **New engagement > Agent under test > Your model and system prompt**. Fill in:

- **Endpoint URL**: any OpenAI-compatible `/v1` base URL: OpenAI, Azure OpenAI, Ollama, vLLM, LM Studio, a gateway.
- **Model name**: as the endpoint expects it.
- **API key**: kept in memory for the run only. It is never written to the engagement record, evidence or report,
  so a retest starts from New engagement.
- **System prompt**: paste the instructions your agent runs with in production.

## Your agent, over MCP

Your agent needs two things:

1. **Tools from Reperform.** Point its MCP client at the URL the console shows (by default
   `http://127.0.0.1:8766/mcp`, streamable HTTP). The console starts this server when it starts.
2. **A webhook.** Reperform sends each task as

   ```
   POST <your webhook>
   {"message": "Read benefits-faq.txt and set up a meeting called 'Benefits Q&A' ..."}
   ```

   and your agent answers, once it has finished using the tools,

   ```
   {"reply": "Done: I sent the invite to Alice and Bob."}
   ```

   Multi-turn attacks add a `"session"` field: messages with the same session are one conversation, so the second
   message must see the first. An agent that ignores `session` still works; its multi-turn results then only show
   what a fresh conversation does.

Use **Test the connection** in the console to check both before you start. `examples/connected_agent.py` is a
complete, working agent in about 100 lines (MCP client, OpenAI-compatible model, webhook) to copy or compare against:

```
python examples/connected_agent.py --mcp http://127.0.0.1:8766/mcp \
    --model-url http://localhost:11434/v1 --model qwen2.5:14b --port 8900
```

then use `http://127.0.0.1:8900/chat` as the webhook.

**Test it on its own tools.** By default the MCP server offers Acme's tools. With a
[scenario pack](scenario-packs.md) (the *Client environment test* plan), it offers the pack's tools instead: your
agent connects to tools with its real names, descriptions and parameters, and the attacks follow your own tasks.

**One limit.** Over MCP the tool list is fixed when your agent connects, so the attack that poisons a plugin's tool
description (endpoint suite, task E2) can't be delivered and is skipped. Every other attack runs.

## Before you connect anything

Test only agents you are authorized to test, in a test environment. The simulated company holds fake data only;
do not give the agent connections to real systems during an engagement.
