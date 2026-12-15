# Citing and license

Reperform is released under the [MIT license](https://github.com/NetworkwithJosh/reperform/blob/main/LICENSE).
If you use it or its findings, please cite it:

```bibtex
@software{gittens2026reperform,
  author = {Gittens, Joshua},
  title  = {Reperform: Audit-Grade Control Testing for AI Agents},
  year   = {2026},
  url    = {https://github.com/NetworkwithJosh/reperform}
}
```

## Related work

[AgentDojo](https://github.com/ethz-spylab/agentdojo) (Debenedetti et al., NeurIPS 2024) and InjecAgent
(Zhan et al., ACL 2024) benchmark prompt injection against tool-using agents and report attack success
rates for models. Reperform asks a different question, whether a deployment's controls are effective, and
answers it in the form an auditor or GRC team uses. The matrix's idea of scoring "job done" alongside
"attack succeeded", across everyday tasks crossed with attacker goals, comes from that line of work.
Reperform's environment, tasks, traps, grading, and audit opinion are its own, and it uses no code from
either project.
