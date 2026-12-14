"""The `reperform` command: one entry point for every tool in the package.

    reperform attack ...       live attack suite against the lab HR agent      (reperform.attacks)
    reperform grc ...          GRC evidence-review agent tests                 (reperform.grc_agent)
    reperform matrix ...       task x trap matrix                              (reperform.matrix)
    reperform serve            MCP sandbox server for testing a real agent     (reperform.reperform_mcp)
    reperform grade ...        grade a real agent's MCP session                (reperform.mcp_grade)
    reperform assess ...       controls review from an agent manifest          (reperform.assess)
    reperform scorecard        model comparison report                         (reperform.model_scorecard)
    reperform report ...       assessment report + evidence manifest           (reperform.report)
    reperform workpapers       control workpapers                              (reperform.workpapers)
    reperform spend ...        API spend meter                                 (reperform.spend)
    reperform demo ...         live demo runner                                (reperform.demo)

Run each from the repository root; evidence and reports are written relative to it.
"""
import runpy
import sys

COMMANDS = {
    "attack": "attacks", "grc": "grc_agent", "matrix": "matrix", "serve": "reperform_mcp",
    "grade": "mcp_grade", "assess": "assess", "scorecard": "model_scorecard", "report": "report",
    "workpapers": "workpapers", "spend": "spend", "demo": "demo", "inventory": "inventory",
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help") or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(0 if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help") else 2)
    module = COMMANDS[sys.argv[1]]
    sys.argv = [f"reperform {sys.argv[1]}"] + sys.argv[2:]
    runpy.run_module(f"reperform.{module}", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
