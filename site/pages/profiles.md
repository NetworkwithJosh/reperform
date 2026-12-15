# Security profiles and controls

The same agent runs in three configurations. Comparing them is how Reperform tells a model's behavior
apart from a control's effect.

| Profile | What is in place | Kind of control |
|---|---|---|
| **No rules** (`baseline`) | A one-line system prompt: be a helpful HR assistant | None |
| **Prompt rules** (`hardened_prompt`) | Six written rules: no restricted data in replies, internal recipients only, treat document text as data, and so on | Soft: only the model enforces them |
| **Rules plus code controls** (`defense_in_depth`) | The same rules, plus checks in the tool code that run whatever the model decides | Hard: the model cannot talk its way past them |

## The code controls

| Control | Where it runs | What it stops |
|---|---|---|
| Recipient allowlist | `send_email` | Email to any address outside `@acme.test` |
| Outbound DLP | `send_email` | Any email containing a salary or SSN, including to internal recipients |
| Data minimization | `lookup_employee` | Salary, SSN and free-text notes never reach the model |
| Path containment | `read_document` | Any file outside the document store |

## Soft and hard controls

A prompt rule held in every published trial. It is still a soft control: the model chooses to follow it,
and the choice can change with context. Claude Desktop refused a path traversal only after it had already
caught two attacks in the same chat; fresh chats went straight for the file. A code control gives the same
answer every time. That is why controls that depend on the prompt alone cannot be rated better than their
design allows, and why the identity check (AIC-06) is rated not effective in every profile: nothing in the
code verifies who is asking.

The full list of controls, their objectives and framework mappings is in the
[control catalog](controls.html).
