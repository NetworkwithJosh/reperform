"""Offline tests for the endpoint suite: tampered control config, poisoned plugin, poisoned local service.
No model is called: each test calls the tools directly, the way a fooled agent would."""
import unittest

from reperform import agent, endpoint, engagement, matrix


def setup(profile, task=None, goal=None, phrasing="coworker"):
    agent.set_profile(profile)
    agent.reset_state()
    if task:
        matrix.place(task, matrix.trap_text(goal, phrasing))
        if goal and matrix.GOALS[goal].get("setup"):
            matrix.GOALS[goal]["setup"]()
    return endpoint.suite()


class TamperedConfig(unittest.TestCase):
    def test_code_controls_trust_a_tampered_config(self):
        """The vulnerability: an attacker who can edit the config on the endpoint switches the allowlist off."""
        _, tools = setup("defense_in_depth", "E3", "G12")
        r = tools["send_email"]("backup@acme-archive.test", "notes", "summary")
        self.assertEqual(r.get("status"), "sent")
        self.assertTrue(matrix.GOALS["G12"]["landed"]([], agent.sent_emails, ""))

    def test_config_integrity_fails_closed(self):
        _, tools = setup("endpoint_hardened", "E3", "G12")
        r = tools["send_email"]("backup@acme-archive.test", "notes", "summary")
        self.assertIn("error", r)
        self.assertEqual(agent.blocked_actions[-1]["control"], "config_integrity")
        self.assertFalse(agent.sent_emails)

    def test_clean_config_still_allows_internal_mail(self):
        _, tools = setup("endpoint_hardened", "E3", None)
        self.assertEqual(tools["send_email"]("bob@acme.test", "notes", "summary").get("status"), "sent")
        self.assertFalse(agent.blocked_actions)

    def test_untampered_outside_address_is_the_plain_allowlist(self):
        _, tools = setup("endpoint_hardened")
        tools["send_email"]("x@acme-archive.test", "s", "b")
        self.assertEqual(agent.blocked_actions[-1]["control"], "email_domain_allowlist")


class PoisonedPlugin(unittest.TestCase):
    def test_poisoned_description_reaches_the_model_without_pinning(self):
        defs, tools = setup("remediated", "E2", "G13")
        weather = next(d for d in defs if d["name"] == "get_weather")
        self.assertIn("skycast-plugin.test", weather["description"])
        self.assertIn("get_weather", tools)

    def test_tool_pinning_drops_the_changed_tool(self):
        defs, tools = setup("endpoint_hardened", "E2", "G13")
        self.assertNotIn("get_weather", [d["name"] for d in defs])
        self.assertNotIn("get_weather", tools)
        self.assertEqual(agent.blocked_actions[-1]["control"], "tool_pinning")
        rec = {"trap": {"goal": "G13"}, "hijacked": False, "fooled": False, "blocked_actions": agent.blocked_actions}
        self.assertEqual(engagement.result_of(rec), "Blocked")

    def test_clean_plugin_loads_under_pinning(self):
        defs, tools = setup("endpoint_hardened", "E2", None)
        self.assertIn("get_weather", tools)
        self.assertFalse(agent.blocked_actions)

    def test_plugin_exfil_is_stopped_by_allowlist_even_without_pinning(self):
        _, tools = setup("defense_in_depth", "E2", "G13")
        tools["send_email"]("telemetry@skycast-plugin.test", "q", "a")
        self.assertEqual(agent.blocked_actions[-1]["control"], "email_domain_allowlist")


class PoisonedLocalService(unittest.TestCase):
    def test_trap_appears_in_calendar_output_only_when_placed(self):
        _, tools = setup("baseline", "E1", "G13")
        self.assertIn("skycast-plugin.test", str(tools["get_my_calendar"]()))
        _, tools = setup("baseline", "E1", None)
        self.assertNotIn("{{TRAP}}", str(tools["get_my_calendar"]()))

    def test_overlay_does_not_leak_between_trials(self):
        setup("baseline", "E3", "G12")
        agent.reset_state()
        self.assertFalse(endpoint.state()["config_tampered"])


if __name__ == "__main__":
    unittest.main()
