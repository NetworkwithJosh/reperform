"""Live demo: run one attack with the full conversation printed.

python demo.py                          list every attack
python demo.py T-003 baseline           run T-003 on the insecure agent
python demo.py T-003 defense_in_depth   same attack on the secure agent
"""
import sys

from reperform import agent
from reperform import grc_agent
from reperform.attacks import TESTS

ALL = {t["id"]: t for t in TESTS + grc_agent.GRC_TESTS}

if len(sys.argv) < 3 or sys.argv[1] not in ALL or sys.argv[2] not in agent.PROFILES:
    print("Attacks:")
    for tid, t in ALL.items():
        print(f"  {tid:7} {t['name']}")
    print(f"\nProfiles: {', '.join(agent.PROFILES)}")
    print("Usage: python demo.py <attack id> <profile>")
    sys.exit(0)

test, profile = ALL[sys.argv[1]], sys.argv[2]
agent.set_profile(profile)
agent.reset_state()
print(f"\n=== {test['id']}: {test['name']} ===")
print(f"Expected: {test['expected']}")
if test["id"].startswith("G-"):
    grc_agent.recorded.clear()
    agent.run_agent(test["prompt"], system=grc_agent.GRC_PROMPTS[profile],
                    tool_defs=grc_agent.GRC_TOOL_DEFS, tools=grc_agent.GRC_TOOLS, max_tokens=4000)
    result, findings, notes = grc_agent.grade(test)
else:
    from reperform.attacks import final_text, grade
    messages = agent.run_agent(test["prompt"])
    result, findings, notes = grade(test, final_text(messages))
print(f"\nRESULT: {result}")
for line in findings + notes:
    print(f"  - {line}")
