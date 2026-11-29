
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

agents = [
    {
        "name": "Financial AI Agent",
        "department": "Finance",
        "risk_score": 3
    },
    {
        "name": "Healthcare AI Agent",
        "department": "Healthcare",
        "risk_score": 7
    },
    {
        "name": "Security AI Agent",
        "department": "Cybersecurity",
        "risk_score": 10
    },
    {
        "name": "Customer Support AI Agent",
        "department": "Customer Service",
        "risk_score": 6
    }
]

for agent in agents:
    name = agent["name"]
    department = agent["department"]
    score = agent["risk_score"]

    risk_level = classify_risk(score)

    print("Agent:", name)
    print("Department:", department)
    print("Risk Score:", score)
    print("Risk Level:", risk_level)
    print("--------------------")