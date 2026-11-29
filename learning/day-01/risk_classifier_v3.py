# Aegis AI Lab
# Day 1: Risk Classifier v3

def classify_risk(risk_score):
    if risk_score < 1 or risk_score > 10:
        return "Invalid Score"
    elif risk_score == 10:
        return "Critical"
    elif risk_score == 1:
        return "Negligible"
    elif risk_score >= 7:
        return "High"
    elif risk_score >= 4:
        return "Medium"
    else:
        return "Low"

agent = {
    "name": "Financial AI Agent",
    "risk_score": 7,
    "department": "Finance",
}
print(agent)