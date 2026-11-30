import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from student1.kb import KnowledgeBase
from student1.scoring import market_rubric, score_market
from student1.verdict import DIMENSIONS, evaluate


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "clean_show_hn", ROOT / "services/scouts/clean_show_hn.py"
)
cleaner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cleaner)
QUERIES = {
    50704595: ("Device open source DAW", "free DAW Linux",
               "established tool maintained", "modal text editors"),
    50699112: ("piano MIDI practice", "wrong note on the sheet",
               "traditional piano microphone", "guitar hero music practice"),
    50701857: ("ZAR deduplication encryption", "GPU compression archivers",
               "restic local storage mode", "many distros adopted"),
    50701582: ("iPhone dictation keyboard", "spokenly open weight",
               "Hex keyboard from Anomaly", "terrible dictation iPhone"),
    50699367: ("Symphony coding agents tickets", "delegate to different models",
               "agents work async", "interrupt me when they need something"),
}


def portfolio():
    return {
        "profile": {"goal": "portfolio", "hours_per_week": 10, "weeks_available": 10},
        "gate_inputs": {"estimated_hours": 100, "duplicate_product": None,
                        "risk_blocker": None},
        "independent_evidence": [
            {"source": "hackernews", "source_key": "a"},
            {"source": "hackernews", "source_key": "b"},
            {"source": "github", "source_key": "c"},
        ],
        "scores": [
            {"dimension": name, "score": value, "confidence": confidence,
             "evidence_ids": ["card_hackernews_1#post"]}
            for name, value, confidence in zip(
                DIMENSIONS, [3.5, 2, 3, 4, 3.5, 4.5], [0.8, 0.7, 0.8, 0.8, 0.8, 0.8]
            )
        ],
    }


class CleaningTests(unittest.TestCase):
    def test_duplicate_html_and_provenance(self):
        source = [{
            "source": "hackernews", "source_id": 7, "title": " Show HN:  A ",
            "discussion_url": "https://news.ycombinator.com/item?id=7",
            "fetched_at": "2026-12-01T01:00:00+05:00", "published_unix": 0,
            "text_html": "A<p>B</p><script>skip</script>",
            "comments": [{"id": 8, "url": "https://news.ycombinator.com/item?id=8",
                          "text_html": "It&#x27;s useful"}],
        }]
        record, = cleaner.normalize_records([source, source])
        self.assertEqual(record["title"], "Show HN: A")
        self.assertEqual(record["text"], "A B")
        self.assertEqual(record["fetched_at"], "2026-11-30T20:00:00.000000+00:00")
        self.assertEqual(record["comments"], [
            {"id": 8, "url": source[0]["comments"][0]["url"], "text": "It's useful"}
        ])


class RetrievalTests(unittest.TestCase):
    def test_snapshot_and_twenty_queries(self):
        snapshot = json.loads((ROOT / "tests/fixtures/show_hn_clean.json").read_text())
        snapshot[1]["niche_tags"] = ["music"]
        with tempfile.TemporaryDirectory() as folder:
            kb = KnowledgeBase(Path(folder) / "kb.sqlite")
            try:
                kb.ingest(snapshot)
                status = kb.status()
                kb.ingest(snapshot)
                self.assertEqual(status, kb.status())
                self.assertEqual(status["cards"], 5)
                self.assertGreaterEqual(status["chunks"], 20)
                hits = 0
                for story_id, queries in QUERIES.items():
                    for query in queries:
                        results = kb.search(query, limit=3, source="hackernews")
                        hits += any(row["card_id"] == f"card_hackernews_{story_id}"
                                    for row in results)
                self.assertEqual(hits, 20)
                evidence = kb.search("wrong note on the sheet", niche="music")[0]
                self.assertEqual(evidence["evidence_id"], "card_hackernews_50699112#comment_50706938")
                self.assertEqual(evidence["url"], "https://news.ycombinator.com/item?id=50706938")
                resolved = kb.get_evidence(evidence["evidence_id"])
                self.assertEqual(resolved["quote"], evidence["quote"])
                self.assertEqual(resolved["url"], evidence["url"])
                with self.assertRaises(LookupError):
                    kb.get_evidence("missing")
                self.assertEqual(kb.search("piano", since="2099-01-01"), [])
                self.assertEqual(kb.search("piano", source="github"), [])
                self.assertEqual(kb.search("piano", niche="unmatched"), [])
            finally:
                kb.close()


class ScoringTests(unittest.TestCase):
    def test_versioned_rubric_examples(self):
        for dimension in ("demand_pain", "competition", "differentiation"):
            rubric = market_rubric(dimension)
            self.assertEqual(rubric["rubric_version"], f"{dimension}@v1")
            self.assertEqual([level["score"] for level in rubric["levels"]], list(range(6)))
            self.assertTrue(all(level["anchor"] and level["example"] for level in rubric["levels"]))

    def test_abstention_and_judgment(self):
        evidence = [{"kind": "pain", "evidence_id": "a", "source_key": "post-1",
                     "source": "hackernews"}]
        self.assertEqual(score_market("competition", evidence)["status"], "abstain")
        direct = dict(evidence[0], kind="direct_competitor")
        gap = dict(evidence[0], kind="gap")
        self.assertEqual(score_market("competition", [direct])["score"], 2)
        self.assertEqual(score_market("differentiation", [gap])["score"], 2)
        judgment = {"evidence_ids": ["a"], "score": 4, "confidence": 0.7,
                    "rubric_version": "demand_pain@v1", "model": "fixture", "reason": "a"}
        self.assertEqual(score_market("demand_pain", evidence * 2, judgment)["score"], 3)
        with self.assertRaises(ValueError):
            score_market("demand_pain", evidence, {**judgment, "evidence_ids": ["made-up"]})


class VerdictTests(unittest.TestCase):
    def test_worked_example_and_determinism(self):
        payload = portfolio()
        result = evaluate(payload)
        self.assertEqual(result, evaluate(payload))
        self.assertEqual((result["score"], result["verdict"], result["stability"]),
                         (70.5, "GO", "BORDERLINE"))
        self.assertIn({"change": "feasibility weight -20%", "verdict": "PIVOT"},
                      result["sensitivity"]["flips"])
        self.assertEqual(result["sensitivity"]["runs"], 14)

    def test_each_gate_and_precedence(self):
        payload = portfolio()
        for changes, gate in [
            ({"estimated_hours": 101}, "feasibility"),
            ({"risk_blocker": "Named legal blocker"}, "risk"),
        ]:
            trial = copy.deepcopy(payload)
            trial["gate_inputs"].update(changes)
            self.assertEqual(evaluate(trial)["gates"][gate], "fail")
            self.assertEqual(evaluate(trial)["verdict"], "NO-GO")
        payload["gate_inputs"]["duplicate_product"] = "Same product"
        self.assertEqual(evaluate(payload)["gates"]["duplicate"], "pass")
        payload["scores"][2]["score"] = 2.99
        self.assertEqual(evaluate(payload)["gates"]["duplicate"], "fail")
        payload["independent_evidence"] = [payload["independent_evidence"][0]] * 5
        self.assertEqual(evaluate(payload)["verdict"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(evaluate(payload)["gates"]["duplicate"], "not_evaluated")

    def test_critic_adjustment(self):
        payload = portfolio()
        objection = {"claim_id": "claim-1", "dimension": "demand_pain",
                     "evidence_ids": ["card_hackernews_2#post"]}
        payload["accepted_objections"] = [objection, objection]
        result = evaluate(payload)
        self.assertEqual(result["scores"][0]["score"], 3.0)
        self.assertAlmostEqual(result["scores"][0]["confidence"], 0.7)
        self.assertEqual(result["verdict"], "PIVOT")

    def test_thresholds_floors_confidence_and_whatif(self):
        payload = portfolio()
        for value, expected in [(2.49, "NO-GO"), (2.5, "PIVOT"),
                                (3.49, "PIVOT"), (3.5, "GO")]:
            for row in payload["scores"]:
                row["score"] = value
            self.assertEqual(evaluate(payload)["verdict"], expected)
        payload["scores"][0]["score"] = 1.49
        for row in payload["scores"][1:]:
            row["score"] = 4.5
        result = evaluate(payload)
        self.assertEqual(result["verdict"], "PIVOT")
        self.assertEqual(result["what_would_make_go"][0]["to"], 1.5)
        payload["scores"][-1]["evidence_ids"] = []
        self.assertEqual(evaluate(payload)["verdict"], "INSUFFICIENT_EVIDENCE")
        payload = portfolio()
        for row in payload["scores"]:
            row["confidence"] = 0.4
        self.assertEqual(evaluate(payload)["verdict"], "INSUFFICIENT_EVIDENCE")


if __name__ == "__main__":
    unittest.main()
