
# Aegis AI Lab
# Interactive AI Agent Risk Dashboard v0.3

import json
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path

import streamlit as st

from aegis.risk_engine import RiskFactors, assess_risk


# STEP 1: Configure the dashboard
st.set_page_config(
    page_title="Aegis AI Lab",
    page_icon="🛡️",
    layout="wide"
)


# STEP 2: Initialize session storage
if "agent_history_registry" not in st.session_state:
    st.session_state.agent_history_registry = {}

if "latest_assessment" not in st.session_state:
    st.session_state.latest_assessment = None


# STEP 3: Dashboard title
st.title("🛡️ Aegis AI Lab")
st.caption("AI Agent Security & Governance Risk Dashboard")

st.info(
    "Methodology: Aegis Prototype Scoring v0.1. "
    "Risk scores are illustrative and do not establish "
    "whether an AI agent is secure."
)


# STEP 4: Load sample AI agents
project_root = Path(__file__).resolve().parent
inventory_path = project_root / "data" / "agents.json"

with open(inventory_path, "r", encoding="utf-8") as file:
    agents = json.load(file)


# STEP 5: Assess sample AI agents
results = []

for agent in agents:

    factors = RiskFactors(
        sensitive_data=agent["sensitive_data"],
        autonomous=agent["autonomous"],
        external_access=agent["external_access"]
    )

    assessment = assess_risk(factors)

    results.append({
        "Agent": agent["name"],
        "Department": agent["department"],
        "Risk Score": assessment.score,
        "Risk Level": assessment.level,
        "Risk Reasons": ", ".join(assessment.reasons)
    })


# STEP 6: Calculate sample inventory metrics
total_agents = len(results)

high_critical = sum(
    1 for agent in results
    if agent["Risk Level"] in ["High", "Critical"]
)


# STEP 7: Display sample metrics
col1, col2 = st.columns(2)

with col1:
    st.metric("Total Sample Agents", total_agents)

with col2:
    st.metric("High/Critical Sample Agents", high_critical)


# STEP 8: Display sample inventory
st.subheader("Sample AI Agent Risk Assessments")

st.dataframe(
    results,
    use_container_width=True,
    hide_index=True
)


# STEP 9: Display sample risk comparison
st.subheader("Sample Risk Score Comparison")

st.bar_chart(
    results,
    x="Agent",
    y="Risk Score"
)


# STEP 10: Create user assessment form
st.divider()

st.header("Assess Your Own AI Agent")

with st.form("agent_assessment_form"):

    agent_name = st.text_input("AI Agent Name")

    department = st.text_input("Department")

    sensitive_data = st.checkbox(
        "Accesses Sensitive Data"
    )

    autonomous = st.checkbox(
        "Operates Autonomously"
    )

    external_access = st.checkbox(
        "Accesses External Systems"
    )

    submitted = st.form_submit_button(
        "Assess AI Agent"
    )


# STEP 11: Process submitted assessments
if submitted:

    if not agent_name.strip() or not department.strip():

        st.error(
            "Please enter an agent name and department."
        )

    else:

        # Collect agent characteristics
        factors = RiskFactors(
            sensitive_data=sensitive_data,
            autonomous=autonomous,
            external_access=external_access
        )

        # Calculate the risk assessment
        assessment = assess_risk(factors)

        # Create a normalized agent lookup key
        agent_key = (
            agent_name.strip().casefold(),
            department.strip().casefold()
        )

        # Access the session registry
        registry = st.session_state.agent_history_registry

        # Register a new agent if it doesn't exist
        if agent_key not in registry:

            registry[agent_key] = {
                "agent_id": str(uuid4()),
                "name": agent_name.strip(),
                "department": department.strip(),
                "history": []
            }

        # Retrieve the registered agent
        registered_agent = registry[agent_key]

        # Create a new assessment record
        history_entry = {
            "assessment_id": str(uuid4()),
            "agent_id": registered_agent["agent_id"],
            "agent": agent_name.strip(),
            "department": department.strip(),
            "assessed_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "sensitive_data": sensitive_data,
            "autonomous": autonomous,
            "external_access": external_access,
            "risk_score": assessment.score,
            "risk_level": assessment.level,
            "risk_factors": assessment.reasons,
            "methodology": "Aegis Prototype Scoring v0.1"
        }

        # Preserve previous assessments
        registered_agent["history"].append(
            history_entry
        )

        # Remember the latest assessment
        st.session_state.latest_assessment = history_entry


# STEP 12: Display the latest assessment
if st.session_state.latest_assessment is not None:

    latest = st.session_state.latest_assessment

    st.subheader("Latest Assessment Results")

    st.write("Agent:", latest["agent"])
    st.write("Department:", latest["department"])

    st.metric(
        "Risk Score",
        f'{latest["risk_score"]}/10'
    )

    st.write(
        "Risk Level:",
        latest["risk_level"]
    )

    st.write(
        "Assessment ID:",
        latest["assessment_id"]
    )

    st.write(
        "Assessed At (UTC):",
        latest["assessed_at"]
    )

    st.write("Risk Factors:")

    if latest["risk_factors"]:

        for reason in latest["risk_factors"]:
            st.write("-", reason)

    else:
        st.write("No selected risk factors.")

    # Generate individual JSON report
    assessment_json = json.dumps(
        latest,
        indent=4
    )

    # Download the latest assessment
    st.download_button(
        label="Download Assessment Report",
        data=assessment_json,
        file_name="aegis_agent_assessment.json",
        mime="application/json"
    )


# STEP 13: Display the AI Agent Registry
st.divider()

st.header("My AI Agent Registry")

registry = st.session_state.agent_history_registry

if registry:

    latest_results = []
    all_history = []

    # Process registered agents
    for registered_agent in registry.values():

        # Get the most recent assessment
        latest = registered_agent["history"][-1]

        latest_results.append({
            "Agent ID": registered_agent["agent_id"],
            "Agent": registered_agent["name"],
            "Department": registered_agent["department"],
            "Risk Score": latest["risk_score"],
            "Risk Level": latest["risk_level"],
            "Assessments": len(
                registered_agent["history"]
            )
        })

        # Collect assessment history
        all_history.extend(
            registered_agent["history"]
        )

    # Calculate registry statistics
    registered_total = len(registry)

    high_critical_registered = sum(
        1 for agent in latest_results
        if agent["Risk Level"] in ["High", "Critical"]
    )

    total_assessments = len(all_history)

    # Display registry metrics
    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric(
            "Registered AI Agents",
            registered_total
        )

    with col2:
        st.metric(
            "Current High/Critical Agents",
            high_critical_registered
        )

    with col3:
        st.metric(
            "Total Assessments",
            total_assessments
        )

    # Display current agent risk
    st.subheader("Current Agent Risk")

    st.dataframe(
        latest_results,
        use_container_width=True,
        hide_index=True
    )

    # Display registered agent comparison
    st.subheader("Registered Agent Risk Comparison")

    chart_data = [
        {
            "Agent": agent["Agent"],
            "Risk Score": agent["Risk Score"]
        }
        for agent in latest_results
    ]

    st.bar_chart(
        chart_data,
        x="Agent",
        y="Risk Score"
    )


    # STEP 14: Assessment history viewer
    st.divider()

    st.subheader("Assessment History")

    selected_key = st.selectbox(
        "Select an AI Agent",
        options=list(registry.keys()),
        format_func=lambda key: (
            f"{registry[key]['name']} "
            f"({registry[key]['department']})"
        )
    )

    selected_agent = registry[selected_key]

    st.write(
        "Agent ID:",
        selected_agent["agent_id"]
    )

    st.write(
        "Total Historical Assessments:",
        len(selected_agent["history"])
    )

    # Display historical assessment records
    st.dataframe(
        selected_agent["history"],
        use_container_width=True,
        hide_index=True
    )

    # Prepare historical risk score data
    history_chart = [
        {
            "Assessment": index,
            "Risk Score": record["risk_score"]
        }
        for index, record in enumerate(
            selected_agent["history"],
            start=1
        )
    ]

    # Display risk score history
    st.subheader("Risk Score History")

    st.line_chart(
        history_chart,
        x="Assessment",
        y="Risk Score"
    )


    # STEP 15: Export assessment history
    history_report = {
        "methodology": "Aegis Prototype Scoring v0.1",
        "total_agents": registered_total,
        "total_assessments": total_assessments,
        "high_critical_agents": high_critical_registered,
        "agents": list(registry.values())
    }

    history_json = json.dumps(
        history_report,
        indent=4
    )

    st.download_button(
        label="Download Complete Assessment History",
        data=history_json,
        file_name="aegis_assessment_history.json",
        mime="application/json"
    )

else:

    st.info(
        "No AI agents registered yet. "
        "Submit an assessment to begin."
    )


# STEP 16: Display prototype limitations
st.divider()

st.caption(
    "Aegis AI Lab v0.3 | Prototype Scoring v0.1 | "
    "Session-based assessment history. "
    "Data is not permanently stored."
)
