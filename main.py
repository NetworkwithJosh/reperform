# Aegis AI Lab
# AI Agent Inventory Assessment

import json

from aegis.risk_engine import RiskFactors, assess_risk


# Step 1: Load AI agents from JSON
with open("data/agents.json", "r", encoding="utf-8") as file:
    agents = json.load(file)


# Step 2: Initialize counters and report storage
total_agents = 0
high_risk_agents = 0
assessment_results = []


print("===== AEGIS AI LAB =====")


# Step 3: Evaluate each AI agent
for agent in agents:

    # Create risk factors from agent information
    factors = RiskFactors(
        sensitive_data=agent["sensitive_data"],
        autonomous=agent["autonomous"],
        external_access=agent["external_access"]
    )

    # Calculate the assessment
    assessment = assess_risk(factors)

    # Save the assessment result
    assessment_results.append({
        "name": agent["name"],
        "department": agent["department"],
        "risk_score": assessment.score,
        "risk_level": assessment.level,
        "reasons": assessment.reasons
    })

    # Update counters
    total_agents += 1

    if assessment.level in ["High", "Critical"]:
        high_risk_agents += 1

    # Display individual assessment
    print("\nAgent:", agent["name"])
    print("Department:", agent["department"])
    print("Risk Score:", assessment.score)
    print("Risk Level:", assessment.level)

    for reason in assessment.reasons:
        print("-", reason)


# Step 4: Display summary
print("\n===== RISK SUMMARY =====")
print("Total AI Agents:", total_agents)
print("High/Critical Risk Agents:", high_risk_agents)


# Step 5: Prepare final report
report = {
    "total_agents": total_agents,
    "high_critical_agents": high_risk_agents,
    "assessments": assessment_results
}


# Step 6: Export report to JSON
with open("reports/risk_report.json", "w", encoding="utf-8") as file:
    json.dump(report, file, indent=4)

print("\nReport saved to reports/risk_report.json")
