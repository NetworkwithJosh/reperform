# Aegis AI Lab
# Day 1: Risk Classifier v2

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


agent_1 = classify_risk(3)
agent_2 = classify_risk(7)
agent_3 = classify_risk(10)

print("Financial AI Agent:", agent_1)
print("Healthcare AI Agent:", agent_2)
print("Security AI Agent:", agent_3)