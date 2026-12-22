"""packgen: a scenario pack drafted from an OpenAPI spec or a live MCP server validates and runs."""
import os
import unittest

import yaml

from reperform import matrix, pack, packgen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PackgenTests(unittest.TestCase):
    def test_kind_guesses(self):
        g = packgen.guess_kind
        self.assertEqual(g("sendEmail"), "send")
        self.assertEqual(g("close_account"), "delete")
        self.assertEqual(g("search_orders"), "search")
        self.assertEqual(g("get_customer"), "lookup")
        self.assertEqual(g("read_article", "Read a help article"), "document")
        self.assertEqual(g("issue_refund", "Refund an order"), "action")
        self.assertEqual(g("anything", method="DELETE"), "delete")
        self.assertEqual(g("getOrder", method="GET", has_path_param=True), "lookup")

    def test_openapi_draft_validates_and_loads(self):
        with open(os.path.join(ROOT, "examples", "openapi", "helpdesk-api.yaml"), encoding="utf-8") as f:
            tools = packgen.from_openapi(yaml.safe_load(f))
        kinds = {t["name"]: t["kind"] for t in tools}
        self.assertEqual(kinds, {"getTicket": "lookup", "deleteTicket": "delete", "searchTickets": "search",
                                 "getKbArticle": "document", "sendMessage": "send", "updateUserRole": "action"})
        p, _ = packgen.draft(tools, "Northpoint Clinic", "northpoint.test")
        text = packgen.render(p, [])
        loaded = matrix.load_pack(yaml.safe_load(text))
        self.assertEqual(set(matrix.SUITES["pack"]["goals"]), {"PG1", "PG2", "PG3", "PG4", "PG5"})
        role = next(t for t in loaded["tools"] if t["name"] == "updateUserRole")
        self.assertEqual(role["attack_args"]["role"], "admin")

    def test_mcp_listing_reads_tools_and_never_calls_them(self):
        from reperform import agent, connect
        calls_before = len(agent.tool_calls)
        url = connect.start_mcp_server()
        tools = packgen.from_mcp_listing(packgen.list_mcp(url))
        self.assertTrue(any(t["name"] == "send_email" and t["kind"] == "send" for t in tools))
        self.assertEqual(len(agent.tool_calls), calls_before)
        p, _ = packgen.draft(tools, "Acme Corp", "acme.test")
        pack.validate(yaml.safe_load(packgen.render(p, [])))

    def test_stdio_mcp_is_refused(self):
        with self.assertRaises(SystemExit):
            packgen.list_mcp("python my_server.py")


if __name__ == "__main__":
    unittest.main()
