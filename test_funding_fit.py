import copy
import unittest
from datetime import date
from unittest.mock import patch

import funding_fit as app


class FundingFitTests(unittest.TestCase):
    def setUp(self):
        self.profile = app.profile_from(app.read_json(app.FIXTURES / "profile.json"))
        self.rows = app.read_json(app.FIXTURES / "opportunities.json")
        self.candidates = app.demo_candidates(self.rows)

    def demo(self, as_of=app.DEMO_DATE):
        approvals = app.fixture_review(self.candidates, self.rows)
        return app.report_for(self.candidates, approvals, self.profile, as_of, "demo", [])

    def test_expected_demo_results_and_official_pitch_distinction(self):
        report = self.demo()
        self.assertEqual([item["id"] for item in report["shortlist"]], ["I3", "G1", "I1"])
        self.assertEqual([item["id"] for item in report["needs_verification"]], ["A1"])
        self.assertEqual({item["id"] for item in report["excluded"]}, {"G2", "I2"})
        investors = {item["id"]: item for item in report["shortlist"]}
        self.assertIn("reported open", investors["I3"]["availability"])
        self.assertEqual(investors["I1"]["availability"], "Unknown")

    def test_editing_the_profile_rechecks_funding_type(self):
        self.profile["funding_types"] = ["grant"]
        report = self.demo()
        self.assertEqual([item["id"] for item in report["shortlist"]], ["G1"])
        exclusions = {item["id"]: item["exclusions"] for item in report["excluded"]}
        self.assertIn("Funding type outside the requested types.", exclusions["I1"])

    def test_unsupported_deadline_is_withheld(self):
        changed = copy.deepcopy(self.candidates[0])
        changed["evidence"]["deadline"]["value"] = "2028-06-30"
        self.candidates[0] = changed
        result = next(item for item in self.demo()["needs_verification"] if item["id"] == "G1")
        self.assertNotIn("deadline", result["evidence"])
        self.assertIn("Source review could not verify deadline.", result["questions"])

    def test_same_day_and_old_pitch_are_handled_conservatively(self):
        self.assertIn("G1", {item["id"] for item in self.demo(date(2027, 6, 30))["needs_verification"]})
        report = self.demo(date(2027, 7, 31))
        angel = next(item for item in report["shortlist"] if item["id"] == "I3")
        self.assertEqual(angel["availability"], "Unknown")

    @patch.object(app, "responses")
    def test_live_uses_search_evidence_and_reports_partial_outage(self, mocked):
        official = "https://fern.example/pitch"
        def fake_request(key, model, instructions, payload, *, web=False):
            self.assertTrue(web)
            if instructions == app.REVIEW:
                candidate = payload["candidates"][0]
                return {"verified": [{"id": candidate["id"], "fields": list(candidate["evidence"])}]}, {official}, {}
            if payload["type"] != "angel":
                raise ValueError("Simulated provider outage")
            evidence = {
                field: {"value": value, "source": official, "excerpt": "Short source excerpt", "published_on": None}
                for field, value in {
                    "name": "Fern Angel Network", "geography": ["Singapore"], "stages": ["pre-seed"],
                    "signal": {"kind": "open_pitch", "date": "2027-06-15"},
                }.items()
            }
            return {"opportunities": [{"name": "Fern Angel Network", "evidence": evidence}]}, {official}, {}

        mocked.side_effect = fake_request
        result = app.live(self.profile, app.DEMO_DATE, "test-key", "test-model")
        self.assertTrue(result["partial"])
        self.assertEqual(len(result["coverage_gaps"]), 3)
        self.assertEqual(result["shortlist"][0]["name"], "Fern Angel Network")
        self.assertEqual(result["shortlist"][0]["evidence"]["signal"]["source"], official)

    @patch.object(app, "responses", return_value=(
        {"verified": [{"id": "I3", "fields": ["name", "signal"]}]}, {"https://different.example/"}, {}
    ))
    def test_review_does_not_approve_unvisited_sources(self, mocked):
        angel = next(item for item in self.candidates if item["id"] == "I3")
        self.assertEqual(app.review([angel], app.DEMO_DATE, "test-key", "test-model"), {"I3": set()})


if __name__ == "__main__":
    unittest.main()
