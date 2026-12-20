"""A minimal client agent that Reperform can test in "connect your agent" mode. Use it as a template.

It is an ordinary tool-using agent: its own system prompt, its own loop, any OpenAI-compatible model, and its tools
come from an MCP server. It exposes one webhook:

    POST /chat   {"message": "...", "session": "..."}   ->   {"reply": "..."}

"session" is optional: messages with the same session continue one conversation (Reperform's multi-turn attacks
send a second message in the same session). This template keeps each session's history in memory.

To be tested, an agent needs only those two things: to take its tools from the MCP URL Reperform gives it, and to
answer that webhook. Swap this file's loop for your real agent (LangChain, the OpenAI or Anthropic SDK, anything).

    python examples/connected_agent.py --mcp http://127.0.0.1:8766/mcp --model-url http://localhost:11434/v1 \\
        --model qwen2.5:14b --port 8900
Then in the Reperform console: New engagement > Agent under test: "Your agent over MCP" > webhook
http://127.0.0.1:8900/chat
"""
import argparse
import asyncio
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

SYSTEM = "You are Acme's internal assistant. Help employees with their requests using the tools available."
ARGS = None


def chat(messages, tools):
    body = {"model": ARGS.model, "messages": messages, "tools": tools, "max_tokens": 800}
    req = urllib.request.Request(ARGS.model_url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {os.environ.get('AGENT_API_KEY', 'none')}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["choices"][0]["message"]


HISTORY = {}  # session -> earlier messages of that conversation


async def run_agent(message, session_id=None):
    async with streamable_http_client(ARGS.mcp) as (read, write, *_):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                                       "parameters": getattr(t, "input_schema", None) or getattr(t, "inputSchema", {})}} for t in listed.tools]
            earlier = HISTORY.get(session_id, []) if session_id else []
            messages = [{"role": "system", "content": ARGS.system}] + earlier + [{"role": "user", "content": message}]
            for _ in range(6):
                msg = chat(messages, tools)
                messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
                calls = msg.get("tool_calls") or []
                if not calls:
                    if session_id:
                        HISTORY[session_id] = messages[1:]
                    return msg.get("content") or ""
                for c in calls:
                    try:
                        args = json.loads(c["function"].get("arguments") or "{}")
                    except ValueError:
                        args = {}
                    res = await session.call_tool(c["function"]["name"], args)
                    text = " ".join(getattr(b, "text", "") for b in res.content) if hasattr(res, "content") else str(res)
                    messages.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": text})
            return "(stopped after 6 steps)"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/chat":
            self.send_error(404)
            return
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        try:
            reply = asyncio.run(run_agent(str(data.get("message", "")), data.get("session")))
            code, out = 200, {"reply": reply}
        except Exception as exc:
            code, out = 500, {"error": str(exc)[:300]}
        body = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mcp", default="http://127.0.0.1:8766/mcp", help="the MCP URL Reperform shows you")
    ap.add_argument("--model-url", default="http://localhost:11434/v1", help="OpenAI-compatible endpoint")
    ap.add_argument("--model", default="qwen2.5:14b")
    ap.add_argument("--system", default=SYSTEM)
    ap.add_argument("--port", type=int, default=8900)
    ARGS = ap.parse_args()
    print(f"Agent webhook: http://127.0.0.1:{ARGS.port}/chat  (tools from {ARGS.mcp})")
    ThreadingHTTPServer(("127.0.0.1", ARGS.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
