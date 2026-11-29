
# Aegis AI Lab
# Database Storage v0.4

import json
import sqlite3
from pathlib import Path


# -----------------------------------
# 1. DATABASE LOCATION
# -----------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATABASE_PATH = PROJECT_ROOT / "data" / "aegis.db"


# -----------------------------------
# 2. CONNECT TO DATABASE
# -----------------------------------

def get_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# -----------------------------------
# 3. CREATE DATABASE TABLES
# -----------------------------------

def initialize_database():
    connection = get_connection()

    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                department TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(name, department)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS assessments (
                assessment_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                assessed_at TEXT NOT NULL,
                sensitive_data INTEGER NOT NULL,
                autonomous INTEGER NOT NULL,
                external_access INTEGER NOT NULL,
                risk_score INTEGER NOT NULL,
                risk_level TEXT NOT NULL,
                risk_factors TEXT NOT NULL,
                methodology TEXT NOT NULL,

                FOREIGN KEY (agent_id)
                    REFERENCES agents(agent_id)
            )
        """)

        connection.commit()

    finally:
        connection.close()


# -----------------------------------
# 4. REGISTER AN AI AGENT
# -----------------------------------

def register_agent(agent_id, name, department, created_at):
    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT INTO agents (
                agent_id,
                name,
                department,
                created_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (agent_id, name, department, created_at)
        )

        connection.commit()

    finally:
        connection.close()


# -----------------------------------
# 5. SAVE A RISK ASSESSMENT
# -----------------------------------

def save_assessment(
    assessment_id,
    agent_id,
    assessed_at,
    sensitive_data,
    autonomous,
    external_access,
    risk_score,
    risk_level,
    risk_factors,
    methodology
):
    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT INTO assessments (
                assessment_id,
                agent_id,
                assessed_at,
                sensitive_data,
                autonomous,
                external_access,
                risk_score,
                risk_level,
                risk_factors,
                methodology
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assessment_id,
                agent_id,
                assessed_at,
                int(sensitive_data),
                int(autonomous),
                int(external_access),
                risk_score,
                risk_level,
                json.dumps(risk_factors),
                methodology
            )
        )

        connection.commit()

    finally:
        connection.close()

def get_assessment_history(agent_id):
    connection = get_connection()
    connection.row_factory = sqlite3.Row

    try:
        cursor = connection.execute(
            """
            SELECT *
            FROM assessments
            WHERE agent_id = ?
            ORDER BY assessed_at ASC, rowid ASC
            """,
            (agent_id,)
        )

        assessments = cursor.fetchall()

        results = []

        for assessment in assessments:
            record = dict(assessment)

            record["sensitive_data"] = bool(record["sensitive_data"])
            record["autonomous"] = bool(record["autonomous"])
            record["external_access"] = bool(record["external_access"])

            record["risk_factors"] = json.loads(record["risk_factors"])

            results.append(record)

        return results

    finally:
        connection.close()