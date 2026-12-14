import os as _os
import sys as _sys
_SRC = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "src")
if _SRC not in _sys.path:
    _sys.path.insert(0, _SRC)

# Reperform
# Automated Database Tests v0.4

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reperform import database


class TestDatabase(unittest.TestCase):

    def setUp(self):
        # Create a temporary folder for each test.
        self.temp_dir = tempfile.TemporaryDirectory()

        # Point the database module to a test database.
        self.test_db = Path(self.temp_dir.name) / "test_reperform.db"

        self.path_patch = patch.object(
            database,
            "DATABASE_PATH",
            self.test_db
        )
        self.path_patch.start()

        # Create the test database tables.
        database.initialize_database()

        self.agent_id = "test-agent-001"

    def tearDown(self):
        # Restore the real database path and remove test files.
        self.path_patch.stop()
        self.temp_dir.cleanup()

    def register_test_agent(self):
        database.register_agent(
            self.agent_id,
            "Test Security Agent",
            "Cybersecurity",
            "2026-10-21T12:00:00+00:00"
        )

    def save_test_assessment(self, assessment_id, score, level):
        database.save_assessment(
            assessment_id,
            self.agent_id,
            "2026-10-21T12:30:00+00:00",
            True,
            False,
            True,
            score,
            level,
            ["Sensitive Data: +3", "External Access: +4"],
            "Reperform Prototype Scoring v0.1"
        )

    def test_database_tables_exist(self):
        connection = database.get_connection()

        try:
            rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        finally:
            connection.close()

        table_names = {row[0] for row in rows}

        self.assertIn("agents", table_names)
        self.assertIn("assessments", table_names)

    def test_register_agent(self):
        self.register_test_agent()

        connection = database.get_connection()

        try:
            row = connection.execute(
                "SELECT name FROM agents WHERE agent_id = ?",
                (self.agent_id,)
            ).fetchone()
        finally:
            connection.close()

        self.assertEqual(row[0], "Test Security Agent")

    def test_save_assessment(self):
        self.register_test_agent()
        self.save_test_assessment("assessment-001", 7, "High")

        history = database.get_assessment_history(self.agent_id)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["risk_score"], 7)
        self.assertEqual(history[0]["risk_level"], "High")

    def test_multiple_assessments(self):
        self.register_test_agent()

        self.save_test_assessment("assessment-001", 7, "High")
        self.save_test_assessment("assessment-002", 7, "High")

        history = database.get_assessment_history(self.agent_id)

        self.assertEqual(len(history), 2)
        self.assertNotEqual(
            history[0]["assessment_id"],
            history[1]["assessment_id"]
        )

    def test_foreign_key_protection(self):
        # An assessment cannot reference an unknown agent.
        with self.assertRaises(sqlite3.IntegrityError):
            self.save_test_assessment(
                "assessment-001",
                7,
                "High"
            )

    def test_duplicate_agent_rejected(self):
        self.register_test_agent()

        with self.assertRaises(sqlite3.IntegrityError):
            self.register_test_agent()


if __name__ == "__main__":
    unittest.main()
