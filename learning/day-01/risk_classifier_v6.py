def classify_risk(risk_score):
    if risk_score < 0 or risk_score > 10:
        return "Invalid Score"
    elif risk_score == 10:
        return "Critical"
    elif risk_score <= 1:
        return "Negligible"
    elif risk_score >= 7:
        return "High"
    elif risk_score >= 4:
        return "Medium"
    else:
        return "Low"

def calculate_risk(sensitive_data, autonomous, external_access):
    risk_score = 0

    if sensitive_data:
        risk_score += 3

    if autonomous:
        risk_score += 3

    if external_access:
        risk_score += 4

    return risk_score

    # AI Agent Characteristics

    sensitive_data = True
    autonomous = False
    external_access = True

    # Calculate the risk score
    risk_score = calculate_risk(
        sensitive_data,
        autonomous,
        external_access
    )

    # Classify the risk
    risk_level = classify_risk(risk_score)

    # Display results
    print("Risk Score:", risk_score)
    print("Risk Level:", risk_level)

agents = [
    {
        "name": "Financial AI Agent",
        "department": "Finance",
        "sensitive_data": True,
        "autonomous": False,
        "external_access": True
    },
    {
        "name": "Healthcare AI Agent",
        "department": "Healthcare",
        "sensitive_data": True,
        "autonomous": True,
        "external_access": False
    },
    {
        "name": "Security AI Agent",
        "department": "Cybersecurity",
        "sensitive_data": True,
        "autonomous": True,
        "external_access": True
    }
]

for agent in agents:
    risk_score = calculate_risk(
        agent["sensitive_data"],
        agent["autonomous"],
        agent["external_access"]
    )

    risk_level = classify_risk(risk_score)

    print("Agent:", agent["name"])
    print("Department:", agent["department"])
    print("Risk Score:", risk_score)
    print("Risk Level:", risk_level)
    print("--------------------")