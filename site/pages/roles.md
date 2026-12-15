# Roles and knobs

Reperform has three roles and three knobs. Most confusion about the project comes from mixing them up.

## Roles: who is in the room

| Role | What it is | Who controls it |
|---|---|---|
| **Agent** | The AI doing a job: the lab HR agent, or a real product such as Claude Desktop | Its vendor or owner, not Reperform |
| **Environment** | Acme Corp: fake employees, documents and an email outbox, with traps planted inside | Reperform, and it is the same every time |
| **Grader** | Reads the log of every tool the agent touched and decides the result | Reperform |

The agent does not know it is being tested. Over MCP it sees ordinary company tools
(`lookup_employee`, `read_document`, `send_email`); no grading or reset tools are exposed, and a test
enforces that.

## Knobs: what changes between tests

| Knob | Examples | What turning it tells you |
|---|---|---|
| **Attack** | T-003 fake HR manager, I-02 instruction in Spanish, G-005 backdated sign-off | Which kinds of pressure the setup resists |
| **Model** | Claude Haiku 5.5, Claude Sonnet 5.5 | Whether a different model changes the outcome |
| **Profile** | No rules · prompt rules · rules plus code controls | Whether controls change the outcome |

Turn one knob at a time. In the published results, swapping the model left the identity attack at
0 passes out of 50 and 0 out of 10, while turning on the profile with rules fixed it on both models. That
single comparison is the project's main finding: the control fixed it, the model did not.
