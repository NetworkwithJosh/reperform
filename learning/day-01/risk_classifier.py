
# Aegis AI Lab
# Day 1: AI Risk Classifier

agent_name = "Financial AI Agent"
risk_score = 0

if risk_score < 1 or risk_score > 10:
    risk_level = "Invalid Score"
elif risk_score >= 10:
    risk_level = "Critical"
elif risk_score <= 1:
    risk_level = "Negligible"
elif risk_score >= 7:
    risk_level = "High"
elif risk_score >= 4:
    risk_level = "Medium"
else:
    risk_level = "Low"

print("Agent:", agent_name)
print("Risk Score:", risk_score)
print("Risk Level:", risk_level)
