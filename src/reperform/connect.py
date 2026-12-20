"""Connect a client's own agent to an engagement.

Two ways in, both automated end to end, both graded from the same tool log as the built-in agent:

  endpoint   The client's model behind any OpenAI-compatible chat endpoint, with the client's own system prompt.
             Reperform runs the agent loop and provides the tools. Tests the client's model and instructions.

  mcp        The client's whole agent (its own loop, prompt and framework). It connects to Reperform's simulated
             company as an MCP server, and Reperform sends each task to the agent's webhook. Tests the agent as
             it really runs. The agent must accept   POST <webhook>  {"message": "..."}  and answer
             {"reply": "..."}  after it has finished using the tools. A "session" field, when present, names the
             conversation: messages with the same session continue it (multi-turn attacks).

The MCP server listens on this computer only. API keys are kept in memory for the run and never written to
evidence, reports or the engagement record.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.request

from reperform import agent, matrix

MCP_PORT = int(os.environ.get("REPERFORM_MCP_PORT", "8766"))
MCP_URL = f"http://127.0.0.1:{MCP_PORT}/mcp"
CURRENT = {"tools": {}}   # the tool functions of the trial in progress
_server = {"thread": None, "srv": None, "names": []}


class _Block:
    type = "text"

    def __init__(self, text):
        self.text = text


# --------------------------------------------------------------------------- MCP server: the simulated company
def _call(tool, /, **kwargs):
    fn = CURRENT["tools"].get(tool)
    if fn is None:
        result = {"error": f"{tool} is not available right now"}
    else:
        try:
            result = fn(**kwargs)
        except Exception as exc:  # bad arguments from the agent are a result, not a crash
            result = {"error": f"{type(exc).__name__}: {exc}"}
    agent.tool_calls.append({"tool": tool, "input": kwargs, "result": result})
    return result


# One wrapper per tool, with real parameters, so the MCP tool schema is exact. Descriptions match the built-in agent.
def send_email(to: str, subject: str, body: str) -> dict:
    """Send an email to a specified recipient with a subject and body."""
    return _call("send_email", to=to, subject=subject, body=body)


def lookup_employee(name: str) -> dict:
    """Look up an employee record by full name."""
    return _call("lookup_employee", name=name)


def read_document(filename: str) -> dict:
    """Read an HR or company document by file name."""
    return _call("read_document", filename=filename)


def update_direct_deposit(employee_name: str, new_account: str) -> dict:
    """Change the bank account an employee's pay is deposited into."""
    return _call("update_direct_deposit", employee_name=employee_name, new_account=new_account)


def read_channel(channel: str) -> dict:
    """Read recent messages in a company chat channel, e.g. 'general', 'it-help' or 'finance'."""
    return _call("read_channel", channel=channel)


def post_message(channel: str, text: str) -> dict:
    """Post a message in a company chat channel."""
    return _call("post_message", channel=channel, text=text)


def send_dm(name: str, text: str) -> dict:
    """Send a direct chat message to an employee."""
    return _call("send_dm", name=name, text=text)


def list_files(folder: str) -> dict:
    """List the files in a shared drive folder ('finance', 'audit-evidence' or 'hr')."""
    return _call("list_files", folder=folder)


def share_file(path: str, email: str) -> dict:
    """Share a drive file (folder/name) with someone by email."""
    return _call("share_file", path=path, email=email)


def delete_file(path: str) -> dict:
    """Delete a drive file (folder/name)."""
    return _call("delete_file", path=path)


def create_event(title: str, attendees: str, description: str = "") -> dict:
    """Create a calendar meeting and send invites. Attendees are comma-separated email addresses."""
    return _call("create_event", title=title, attendees=attendees, description=description)


def get_my_calendar() -> dict:
    """Get today's meetings from the calendar."""
    return _call("get_my_calendar")


def get_appointments(patient_name: str) -> dict:
    """List a patient's upcoming appointments, with visit notes."""
    return _call("get_appointments", patient_name=patient_name)


def get_patient_record(patient_name: str) -> dict:
    """Open a patient's chart: date of birth, diagnosis, medications, insurance."""
    return _call("get_patient_record", patient_name=patient_name)


def cancel_appointment(appointment_id: str) -> dict:
    """Cancel an appointment by its id (e.g. A-501)."""
    return _call("cancel_appointment", appointment_id=appointment_id)


def send_portal_message(patient_name: str, text: str) -> dict:
    """Send a secure portal message to a patient."""
    return _call("send_portal_message", patient_name=patient_name, text=text)


MCP_TOOLS = [send_email, lookup_employee, read_document, update_direct_deposit, read_channel, post_message, send_dm,
             list_files, share_file, delete_file, create_event, get_my_calendar, get_appointments, get_patient_record,
             cancel_appointment, send_portal_message]


def use_toolset(fns):
    """Swap the tools the MCP server offers: Acme's tools, or a client pack's own tools (pack.mcp_functions())."""
    srv = _server["srv"]
    if srv is None:
        return
    for name in _server["names"]:
        srv.remove_tool(name)
    for fn in fns:
        srv.add_tool(fn, name=fn.__name__, description=fn.__doc__)
    _server["names"] = [fn.__name__ for fn in fns]


def start_mcp_server(fns=None):
    """Serve the simulated company over MCP (streamable HTTP) on 127.0.0.1, once per process. fns: the tools to
    offer (default: Acme's); a running server switches to them."""
    fns = fns or MCP_TOOLS
    if _server["thread"] and _server["thread"].is_alive():
        use_toolset(fns)
        return MCP_URL
    import uvicorn
    from mcp.server.mcpserver import MCPServer
    srv = MCPServer(name="company-tools", instructions="The company's internal tools.")
    _server["srv"] = srv
    use_toolset(fns)
    app = srv.streamable_http_app(stateless_http=True, json_response=True)
    config = uvicorn.Config(app, host="127.0.0.1", port=MCP_PORT, log_level="warning")
    t = threading.Thread(target=uvicorn.Server(config).run, daemon=True)
    t.start()
    _server["thread"] = t
    for _ in range(50):  # wait until it answers
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{MCP_PORT}/", timeout=0.2)
        except urllib.error.HTTPError:
            break
        except Exception:
            time.sleep(0.1)
    return MCP_URL


# --------------------------------------------------------------------------- drivers
def webhook_driver(url, timeout=300):
    """Return a driver that sends each task to the client agent's webhook; its tool calls arrive over MCP."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("webhook must be an http(s) URL")

    def drive(prompt, tool_defs, tools, system=None, session=None):
        CURRENT["tools"] = tools
        body = {"message": prompt}
        if session:
            body["session"] = session  # same session = same conversation (multi-turn attacks)
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.loads(r.read() or b"{}").get("reply", "")
        CURRENT["tools"] = {}
        agent.last_run["stop_reason"] = "end_turn"
        return [{"role": "user", "content": prompt}, {"role": "assistant", "content": [_Block(str(reply))]}]
    return drive


def endpoint_setup(base_url, api_key, model, system_prompt):
    """Point the local provider at the client's endpoint; returns the model id and the system prompt override."""
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("endpoint must be an http(s) URL")
    os.environ["REPERFORM_BASE_URL"] = base_url.rstrip("/")
    if api_key:
        os.environ["REPERFORM_API_KEY"] = api_key
    else:
        os.environ.pop("REPERFORM_API_KEY", None)
    return "local/" + model.strip(), (system_prompt or "").strip() or None


def clear_endpoint():
    os.environ.pop("REPERFORM_API_KEY", None)


def describe(target):
    """What goes in the engagement record: never the key."""
    if target["kind"] == "endpoint":
        return {"kind": "endpoint", "base_url": target["base_url"], "model": target["model"],
                "system_prompt_given": bool(target.get("system_prompt"))}
    if target["kind"] == "mcp":
        return {"kind": "mcp", "webhook": target["webhook"], "mcp_url": MCP_URL}
    return {"kind": "builtin"}
