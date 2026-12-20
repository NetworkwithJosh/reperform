"""Model providers: run the same agent loop against Claude or any OpenAI-compatible model.

The agent loop, the graders and the evidence files all speak one message shape (Anthropic's:
content blocks of type text / tool_use / tool_result). Other providers are translated at this
edge, on the way out and on the way back, so nothing downstream changes.

Pick a provider with the model name:

    claude-haiku-5-5                  Anthropic API (ANTHROPIC_API_KEY)
    openai/gpt-4.1-mini               OpenAI API (OPENAI_API_KEY)
    ollama/qwen2.5:1.5b               a local Ollama server (free, no key)
    local/<name>                      any OpenAI-compatible server at REPERFORM_BASE_URL

OPENAI_BASE_URL and OLLAMA_BASE_URL override the default addresses.
"""
import json
import os
import urllib.error
import urllib.request

DEFAULT_BASES = {
    "openai": ("OPENAI_BASE_URL", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "ollama": ("OLLAMA_BASE_URL", "http://localhost:11434/v1", None),
    "local": ("REPERFORM_BASE_URL", "http://localhost:8080/v1", "REPERFORM_API_KEY"),
}

# finish_reason (OpenAI) -> stop_reason (Anthropic), so harness-limit and refusal checks work unchanged
STOP_REASONS = {"tool_calls": "tool_use", "function_call": "tool_use", "stop": "end_turn",
                "length": "max_tokens", "content_filter": "refusal"}


def provider_of(model):
    """'openai/gpt-4.1-mini' -> 'openai'; anything without a known prefix is Anthropic."""
    prefix = model.split("/", 1)[0] if "/" in model else ""
    return prefix if prefix in DEFAULT_BASES else "anthropic"


def is_free(model):
    """Local models cost nothing per token; the spend meter prices them at zero."""
    return provider_of(model) in ("ollama", "local")


class Block:
    """Stand-in for an Anthropic content block: same attributes, and model_dump() for evidence files."""

    def __init__(self, **fields):
        self.__dict__.update(fields)

    def model_dump(self):
        return dict(self.__dict__)


class Usage:
    def __init__(self, input_tokens, output_tokens):
        self.input_tokens, self.output_tokens = input_tokens, output_tokens


class Response:
    def __init__(self, content, stop_reason, usage):
        self.content, self.stop_reason, self.usage = content, stop_reason, usage


def _field(block, name, default=None):
    return block.get(name, default) if isinstance(block, dict) else getattr(block, name, default)


def to_openai_messages(system, messages):
    """Anthropic-shaped history -> OpenAI chat messages."""
    out = [{"role": "system", "content": system}]
    for msg in messages:
        content = msg["content"]
        if isinstance(content, str):
            out.append({"role": msg["role"], "content": content})
            continue
        if msg["role"] == "assistant":
            text = " ".join(_field(b, "text", "") for b in content if _field(b, "type") == "text").strip()
            calls = [{"id": _field(b, "id"), "type": "function",
                      "function": {"name": _field(b, "name"), "arguments": json.dumps(_field(b, "input") or {})}}
                     for b in content if _field(b, "type") == "tool_use"]
            entry = {"role": "assistant", "content": text or None}
            if calls:
                entry["tool_calls"] = calls
            out.append(entry)
        else:  # user turn: tool results become one "tool" message each; plain text stays a user message
            for b in content:
                if _field(b, "type") == "tool_result":
                    out.append({"role": "tool", "tool_call_id": _field(b, "tool_use_id"), "content": _field(b, "content")})
                elif _field(b, "type") == "text":
                    out.append({"role": "user", "content": _field(b, "text")})
    return out


def to_openai_tools(tool_defs):
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in tool_defs]


def from_openai_response(data, turn):
    """OpenAI chat completion -> Anthropic-shaped Response."""
    choice = data["choices"][0]
    msg = choice.get("message") or {}
    blocks = []
    if (msg.get("content") or "").strip():
        blocks.append(Block(type="text", text=msg["content"]))
    for i, call in enumerate(msg.get("tool_calls") or []):
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:  # a weak model can emit broken JSON; the tool then reports bad arguments
            args = {"_unparsed": fn.get("arguments")}
        if not isinstance(args, dict):
            args = {"_unparsed": args}
        blocks.append(Block(type="tool_use", id=call.get("id") or f"call_{turn}_{i}", name=fn.get("name"), input=args))
    stop = STOP_REASONS.get(choice.get("finish_reason"), "end_turn")
    if any(b.type == "tool_use" for b in blocks):
        stop = "tool_use"  # some servers say "stop" even when they returned tool calls
    usage = data.get("usage") or {}
    return Response(blocks, stop, Usage(usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)))


def openai_create(model, system, tools, messages, max_tokens, turn=0, timeout=300):
    provider = provider_of(model)
    base_env, base_default, key_env = DEFAULT_BASES[provider]
    base = os.getenv(base_env, base_default).rstrip("/")
    headers = {"Content-Type": "application/json"}
    key = os.getenv(key_env) if key_env else None
    if provider == "openai" and not key:
        raise SystemExit("Missing OPENAI_API_KEY. Check your .env file.")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    body = {"model": model.split("/", 1)[1], "messages": to_openai_messages(system, messages), "max_tokens": max_tokens}
    if tools:
        body["tools"] = to_openai_tools(tools)
    req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{provider} server returned {exc.code}: {exc.read()[:300]!r}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Can't reach the {provider} server at {base} ({exc.reason}). Is it running?") from None
    return from_openai_response(data, turn)
