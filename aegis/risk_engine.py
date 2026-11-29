# Aegis AI Lab
# Risk Assessment Engine v0.1

from dataclasses import dataclass


@dataclass
class RiskFactors:
    sensitive_data: bool
    autonomous: bool
    external_access: bool


@dataclass
class RiskAssessment:
    score: int
    level: str
    reasons: list[str]


RISK_WEIGHTS = {
    "sensitive_data": 3,
    "autonomous": 3,
    "external_access": 4,
}


def classify_risk(score: int) -> str:
    if not isinstance(score, int) or isinstance(score, bool):
        raise TypeError("Risk score must be an integer")

    if not 0 <= score <= 10:
        raise ValueError("Risk score must be between 0 and 10")

    if score == 10:
        return "Critical"
    if score >= 7:
        return "High"
    if score >= 4:
        return "Medium"
    if score >= 2:
        return "Low"
    return "Negligible"


def assess_risk(factors: RiskFactors) -> RiskAssessment:
    score = 0
    reasons = []

    for factor, weight in RISK_WEIGHTS.items():
        value = getattr(factors, factor)

        if not isinstance(value, bool):
            raise TypeError(f"{factor} must be True or False")

        if value:
            score += weight
            reasons.append(
                f"{factor.replace('_', ' ').title()}: +{weight}"
            )

    return RiskAssessment(
        score=score,
        level=classify_risk(score),
        reasons=reasons,
    )
