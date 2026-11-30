"""Deterministic gates, confidence, threshold and counterfactual evaluation."""

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path


DIMENSIONS = ("demand_pain", "competition", "differentiation",
              "feasibility", "risk", "learning")


def load_config():
    path = os.environ.get("VERDICT_CONFIG", Path(__file__).with_name("verdict.json"))
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass
class Decision:
    verdict: str
    score: float | None
    reason: str


def decide(scores, weights, gates, confidence, config):
    for name, reason in gates.items():
        if reason:
            verdict = "INSUFFICIENT_EVIDENCE" if name == "evidence" else "NO-GO"
            return Decision(verdict, None, reason)
    if confidence < config["min_confidence"]:
        return Decision("INSUFFICIENT_EVIDENCE", None, "Overall confidence is too low")
    score = math.fsum(weight * value for weight, value in zip(weights, scores)) / 5
    if score >= config["T_go"] and min(scores[:5]) >= config["floor"]:
        return Decision("GO", score, "GO threshold and all five floors met")
    if score >= config["T_no"]:
        return Decision("PIVOT", score, "GO threshold or a dimension floor was missed")
    return Decision("NO-GO", score, "Below the NO-GO threshold")


def evaluate(payload, config=None, include_whatif=True):
    config = load_config() if config is None else config
    profile = payload["profile"]
    gate_inputs = payload["gate_inputs"]
    weights = config["weights"][profile["goal"]]
    if (len(weights) != len(DIMENSIONS) or any(not 0 <= w < 100 for w in weights)
        or not math.isclose(sum(weights), 100)):
        raise ValueError("Weights must contain six percentages summing to 100")
    rows = {row["dimension"]: row for row in payload["scores"]}
    if len(rows) != len(payload["scores"]) or not set(rows) <= set(DIMENSIONS):
        raise ValueError("Unknown or duplicate dimensions")
    accepted = {}
    for objection in payload.get("accepted_objections", []):
        dimension = objection["dimension"]
        if dimension not in rows or not objection.get("evidence_ids"):
            raise ValueError("Accepted objections need a scored dimension and evidence IDs")
        accepted.setdefault(dimension, {})[objection["claim_id"]] = objection["evidence_ids"]
    scores = []
    confidences = []
    missing = []
    for dimension in DIMENSIONS:
        row = rows.get(dimension, {})
        value = row.get("score")
        confidence = row.get("confidence", 0)
        if value is None or not row.get("evidence_ids"):
            missing.append(dimension)
            value, confidence = 0, 0
        if not 0 <= value <= 5 or not 0 <= confidence <= 1:
            raise ValueError("Scores and confidence are out of range")
        if dimension in accepted and dimension not in missing:
            objections = accepted[dimension]
            value = max(0, value - min(1, 0.5 * len(objections)))
            confidence = max(0, confidence - 0.1 * len(objections))
            rows[dimension] = {
                **row, "score": value, "confidence": confidence,
                "objection_evidence_ids": sorted({
                    evidence_id for ids in objections.values() for evidence_id in ids
                }),
            }
        scores.append(value)
        confidences.append(confidence)

    # Count independent source identities separately from platform coverage.
    evidence = payload["independent_evidence"]
    sources = {entry["source_key"] for entry in evidence}
    platforms = {entry["source"] for entry in evidence}
    confidence = 0.7 * math.fsum(confidences) / 6 + 0.3 * min(1, len(sources) / 5)
    hours = gate_inputs.get("available_hours")
    if hours is None:
        hours = profile["hours_per_week"] * profile["weeks_available"]
    effort = gate_inputs.get("estimated_hours")
    if hours < 0 or (effort is not None and effort < 0):
        raise ValueError("Hours must be nonnegative")
    duplicate = gate_inputs.get("duplicate_product")
    evidence_problem = None
    if len(sources) < 3 or len(platforms) < 2:
        evidence_problem = "Need three independent sources across two platforms"
    elif missing or effort is None or "risk_blocker" not in gate_inputs or "duplicate_product" not in gate_inputs:
        evidence_problem = "Missing scores or gate inputs: " + (", ".join(missing) or "check gate inputs")
    gates = {
        "evidence": evidence_problem,
        "feasibility": f"Needs {effort - hours:g} more hours" if effort is not None and effort > hours else None,
        "risk": gate_inputs.get("risk_blocker"),
        "duplicate": f"Duplicates {duplicate}" if duplicate and scores[2] < 3 else None,
    }
    base = decide(scores, weights, gates, confidence, config)
    weakest = DIMENSIONS[min(range(6), key=scores.__getitem__)] if not missing else None

    def with_scores(changed):
        trial_gates = {**gates, "duplicate":
                       f"Duplicates {duplicate}" if duplicate and changed[2] < 3 else None}
        return decide(changed, weights, trial_gates, confidence, config)

    trials = []
    if base.score is not None:
        for i, weight in enumerate(weights):
            for change in (-0.2, 0.2):
                delta = weight * change
                changed_weights = [w - delta * w / (100 - weight) for w in weights]
                changed_weights[i] = weight + delta
                trial = decide(scores, changed_weights, gates, confidence, config)
                trials.append((f"{DIMENSIONS[i]} weight {change:+.0%}", trial.verdict))
        i = min(range(6), key=confidences.__getitem__)
        for change in (-1, 1):
            altered = scores.copy()
            altered[i] = min(5, max(0, altered[i] + change))
            trials.append((f"{DIMENSIONS[i]} score {change:+}", with_scores(altered).verdict))

    suggestions = []
    if include_whatif and base.verdict != "GO" and not any(
        gates[name] for name in ("evidence", "feasibility", "risk")
    ) and confidence >= config["min_confidence"]:
        for i, value in enumerate(scores):
            floor = config["floor"] if i < 5 else 0
            weight = weights[i]
            required_gain = 0 if not weight else (
                config["T_go"] * 5 - math.fsum(w * s for w, s in zip(weights, scores))
            ) / weight
            target = max(value + max(0, required_gain), floor,
                         3 if duplicate and i == 2 else 0)
            target = math.ceil(round(target * 100, 9)) / 100
            if not value < target <= 5:
                continue
            modified = scores.copy()
            modified[i] = target
            trial = with_scores(modified)
            if trial.verdict == "GO":
                suggestions.append({"dimension": DIMENSIONS[i], "from": value, "to": target,
                                    "new_score": trial.score, "new_verdict": trial.verdict})
        suggestions.sort(key=lambda item: item["to"] - item["from"])

    flips = [{"change": change, "verdict": verdict}
             for change, verdict in trials if verdict != base.verdict]
    reasons = {}
    blocked = False
    for name, reason in gates.items():
        reasons[name] = "not_evaluated" if blocked else ("fail" if reason else "pass")
        blocked = blocked or bool(reason)
    return {
        "idea_id": payload.get("idea_id"), "version": payload.get("version"),
        "run_id": payload.get("run_id"), "verdict": base.verdict, "reason": base.reason,
        "score": base.score, "confidence": confidence, "gates": reasons,
        "weights": dict(zip(DIMENSIONS, weights)), "scores": list(rows.values()),
        "thresholds": {key: config[key] for key in ("T_go", "T_no", "floor", "min_confidence")},
        "weakest_dimension": weakest,
        "stability": ("BORDERLINE" if flips else "STABLE") if trials else None,
        "sensitivity": {"runs": len(trials), "flipped": len(flips), "flips": flips},
        "what_would_make_go": suggestions[:1], "versions": {"engine": config["version"]},
    }
