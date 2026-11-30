RUBRICS = {
    "demand_pain": (
        "No usable pain signal", "One weak pain signal", "One firsthand pain signal",
        "Recurring pain across independent sources", "Strong recurring pain across platforms",
        "Strong recurring pain across platforms with growth",
    ),
    "competition": (
        "Many strong direct alternatives", "Several strong direct alternatives",
        "Multiple direct alternatives", "Some direct competition",
        "Few or weak direct alternatives", "Well-supported room to enter",
    ),
    "differentiation": (
        "Core features already available", "Only superficial differences",
        "Some differences with little gap evidence", "One clear underserved gap",
        "Several independently supported gaps", "Strong evidence of an underserved segment",
    ),
}


RUBRIC_EXAMPLES = {
    "demand_pain": (
        "Launch announcement with no report of a user problem.",
        "One secondhand report says exporting can be inconvenient.",
        "One teacher reports spending an hour each week reformatting exports.",
        "Three independent teachers on one platform report the same weekly job.",
        "Independent school staff discuss the same recurring job on two platforms.",
        "Reports recur across platforms and monthly counts show sustained growth.",
    ),
    "competition": (
        "Several mature products already serve the same users and workflow.",
        "Multiple established alternatives cover the core workflow.",
        "Two independently verified products solve the same core problem.",
        "One direct alternative covers the primary use case.",
        "A scoped market review turns up only a weak partial alternative.",
        "Independent market reviews support that the defined segment is underserved.",
    ),
    "differentiation": (
        "A direct competitor already provides the same core features.",
        "The proposed change is mostly branding or visual styling.",
        "A different workflow is proposed with limited evidence of an unmet need.",
        "A cited user request identifies a clear gap in existing tools.",
        "Independent evidence supports several missing features in the target segment.",
        "Independent reports and competitor comparisons support the same underserved segment.",
    ),
}


def market_rubric(dimension):
    if dimension not in RUBRICS:
        raise ValueError("Unknown market dimension")
    return {
        "dimension": dimension,
        "rubric_version": f"{dimension}@v1",
        "levels": [
            {"score": score, "anchor": anchor, "example": example}
            for score, (anchor, example) in enumerate(zip(RUBRICS[dimension], RUBRIC_EXAMPLES[dimension]))
        ],
    }


def score_market(dimension, evidence, judgment=None):
    rubric_version = market_rubric(dimension)["rubric_version"]
    relevant = {
        "demand_pain": {"pain"},
        "competition": {"direct_competitor", "market_review"},
        "differentiation": {"gap", "direct_competitor"},
    }[dimension]
    observations = [item for item in evidence if item["kind"] in relevant]
    if not observations:
        return {"dimension": dimension, "status": "abstain", "score": None,
                "confidence": 0, "evidence_ids": [], "reason": "No relevant evidence",
                "rubric_version": rubric_version, "model": None}

    ids = sorted({item["evidence_id"] for item in observations})
    sources = {item["source_key"] for item in observations}
    counts = {kind: len({item.get("subject_key") or item["source_key"]
                         for item in observations if item["kind"] == kind})
              for kind in relevant}
    platforms = {item["source"] for item in observations}
    if dimension == "demand_pain":
        features_score = min(4 if len(platforms) > 1 else 3, 1 + counts["pain"])
    elif dimension == "competition":
        features_score = max(0, (4 if counts["market_review"] else 3)
                             - counts["direct_competitor"])
    else:
        features_score = min(5, counts["gap"] * 2)
    score = float(features_score)
    confidence = min(0.8, 0.25 + 0.12 * len(sources))
    indicators = ", ".join(f"{kind}={count}" for kind, count in sorted(counts.items()))
    reason = f"Computed {features_score}/5 from {indicators}. Evidence: {', '.join(ids)}."
    model = None
    if judgment is not None:
        if (not set(judgment["evidence_ids"]) or not set(judgment["evidence_ids"]) <= set(ids)
            or not 0 <= judgment["score"] <= 5 or not 0 <= judgment["confidence"] <= 1
            or judgment["rubric_version"] != rubric_version):
            raise ValueError("Invalid scoring model judgment")
        score = (score + judgment["score"]) / 2
        confidence = min(confidence, judgment["confidence"])
        reason = f"{reason} {judgment['reason']}"
        model = judgment["model"]
    return {"dimension": dimension, "status": "scored", "score": score,
            "confidence": confidence, "evidence_ids": ids, "reason": reason,
            "features": {**counts, "independent_sources": len(sources), "platforms": len(platforms)},
            "rubric_version": rubric_version, "model": model}
