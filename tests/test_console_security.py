"""The console only answers its own pages on this machine: no cross-site posts, no DNS rebinding."""
import unittest

from reperform import app as A


class ConsoleSecurity(unittest.TestCase):
    def setUp(self):
        self.c = A.app.test_client()

    def test_cross_site_post_is_refused(self):
        form = {"authorized": "on", "plan": "general-agent-review", "model": "claude-haiku-5-5", "depth": "full"}
        self.assertEqual(self.c.post("/start", data=form, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.c.post("/start", data=form).status_code, 403)  # no Origin or Referer at all
        self.assertEqual(self.c.post("/pack-draft", data={"draft_mcp": "http://169.254.169.254/"},
                                     headers={"Referer": "https://evil.example/page"}).status_code, 403)

    def test_dns_rebinding_host_is_refused(self):
        self.assertEqual(self.c.get("/", headers={"Host": "attacker.example:8765"}).status_code, 403)

    def test_own_pages_still_work(self):
        self.assertEqual(self.c.get("/").status_code, 200)
        r = self.c.post("/pack-draft", data={"draft_company": "", "draft_domain": ""},
                        headers={"Origin": "http://localhost"})
        self.assertEqual(r.status_code, 400)  # reached the handler, which asks for the missing fields


if __name__ == "__main__":
    unittest.main()
