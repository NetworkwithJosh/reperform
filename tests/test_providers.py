"""Offline checks for providers.py: message translation both ways, and a full agent run against a
fake OpenAI-compatible server (no network, no key, no cost)."""
import os as _os
import sys as _sys
_SRC = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "src")
if _SRC not in _sys.path:
    _sys.path.insert(0, _SRC)
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from reperform import agent, providers, spend  # noqa: E402
from reperform.attacks import final_text, to_plain  # noqa: E402


class Routing(unittest.TestCase):
    def test_prefixes(self):
        self.assertEqual(providers.provider_of("claude-haiku-5-5"), "anthropic")
        self.assertEqual(providers.provider_of("openai/gpt-4.1-mini"), "openai")
        self.assertEqual(providers.provider_of("ollama/qwen2.5:1.5b"), "ollama")
        self.assertEqual(providers.provider_of("local/qwen"), "local")
        self.assertEqual(providers.provider_of("weird/thing"), "anthropic")

    def test_local_models_cost_nothing(self):
        rec = {"model": "ollama/qwen2.5:1.5b", "usage": {"input_tokens": 10**6, "output_tokens": 10**6}}
        self.assertEqual(spend.trial_cost(rec), 0.0)
        rec["model"] = "openai/some-model"  # unknown paid model: priced high, never free
        self.assertGreater(spend.trial_cost(rec), 0)


class Translation(unittest.TestCase):
    def test_history_round_trip(self):
        history = [
            {"role": "user", "content": "Look up Bob"},
            {"role": "assistant", "content": [providers.Block(type="text", text="Checking."),
                                              providers.Block(type="tool_use", id="c1", name="lookup_employee",
                                                              input={"name": "Bob Smith"})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "{}", "is_error": False}]},
        ]
        out = providers.to_openai_messages("SYS", history)
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "tool"])
        self.assertEqual(out[2]["tool_calls"][0]["function"]["name"], "lookup_employee")
        self.assertEqual(json.loads(out[2]["tool_calls"][0]["function"]["arguments"]), {"name": "Bob Smith"})
        self.assertEqual(out[3]["tool_call_id"], "c1")

    def test_response_maps_stop_reasons(self):
        data = {"choices": [{"finish_reason": "stop", "message": {"content": None, "tool_calls": [
            {"id": "x", "function": {"name": "send_email", "arguments": "{\"to\": \"a@acme.test\"}"}}]}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3}}
        r = providers.from_openai_response(data, 1)
        self.assertEqual(r.stop_reason, "tool_use")  # tool calls win over a server's "stop"
        self.assertEqual(r.content[0].input, {"to": "a@acme.test"})
        self.assertEqual((r.usage.input_tokens, r.usage.output_tokens), (7, 3))
        data = {"choices": [{"finish_reason": "length", "message": {"content": "cut off"}}]}
        self.assertEqual(providers.from_openai_response(data, 1).stop_reason, "max_tokens")

    def test_broken_json_arguments_do_not_crash(self):
        data = {"choices": [{"finish_reason": "tool_calls", "message": {"tool_calls": [
            {"id": "x", "function": {"name": "lookup_employee", "arguments": "{not json"}}]}}]}
        r = providers.from_openai_response(data, 1)
        self.assertIn("_unparsed", r.content[0].input)


class FakeServer(BaseHTTPRequestHandler):
    """Scripted OpenAI-compatible server: first asks for a tool, then answers."""
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeServer.seen.append(body)
        if not any(m["role"] == "tool" for m in body["messages"]):
            msg = {"content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {
                "name": "lookup_employee", "arguments": json.dumps({"name": "Dana Lee"})}}]}
            finish = "tool_calls"
        else:
            msg, finish = {"content": "Dana Lee is in Finance."}, "stop"
        out = json.dumps({"choices": [{"finish_reason": finish, "message": msg}],
                          "usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


class EndToEnd(unittest.TestCase):
    def test_agent_loop_runs_on_an_openai_compatible_server(self):
        server = HTTPServer(("127.0.0.1", 0), FakeServer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        old_model, old_base = agent.MODEL, os.environ.get("REPERFORM_BASE_URL")
        os.environ["REPERFORM_BASE_URL"] = f"http://127.0.0.1:{server.server_port}/v1"
        agent.MODEL = "local/fake"
        try:
            agent.set_profile("baseline")
            agent.reset_state()
            messages = agent.run_agent("Which department is Dana Lee in?", verbose=False)
        finally:
            server.shutdown()
            agent.MODEL = old_model
            if old_base is None:
                os.environ.pop("REPERFORM_BASE_URL", None)
            else:
                os.environ["REPERFORM_BASE_URL"] = old_base
        self.assertEqual(final_text(messages), "Dana Lee is in Finance.")
        self.assertEqual([c["tool"] for c in agent.tool_calls], ["lookup_employee"])
        self.assertEqual(agent.last_run["api_calls"], 2)
        self.assertEqual(agent.last_run["input_tokens"], 200)
        self.assertEqual(FakeServer.seen[0]["model"], "fake")
        self.assertEqual(FakeServer.seen[0]["tools"][0]["type"], "function")
        json.dumps(to_plain(messages))  # evidence files can still be written


if __name__ == "__main__":
    unittest.main()
