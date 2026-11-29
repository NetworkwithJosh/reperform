import os

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

if not os.getenv("ANTHROPIC_API_KEY"):
    raise SystemExit("Missing ANTHROPIC_API_KEY. Check your .env file.")

client = Anthropic()

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=200,
    messages=[{"role": "user", "content": "Say hi in one sentence."}],
)

print(response.content[0].text)
print("stop_reason:", response.stop_reason)
print("usage:", response.usage)
