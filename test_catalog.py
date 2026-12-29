import copy
import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import catalog
import scraper

GLOBAL = "global-food:food-access:2027-june"
CLOSED = "global-food:food-access:2027-may"
PILOT = "id-pilot:nusantara-pilot:evergreen"
INVESTOR = "sea-vc:circular-fund:evergreen"
AS_OF = catalog.parse_instant("2027-06-15T12:00:00+00:00")


def ids(report, status):
    return {item["id"] for item in report[status]}


def text_pdf():
    stream = b"BT /F1 12 Tf 10 50 Td (Funding terms) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return pdf + b"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n%d\n%%%%EOF\n" % xref


class ScraperCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "funding.sqlite3"
        catalog.migrate(self.path)
        self.db = catalog.connect(self.path)
        self.addCleanup(self.db.close)
        self.registry = scraper.get_registry(scraper.ROOT / "fixtures" / "sources.json")
        self.seed = scraper.scrape(self.registry, clock=AS_OF)
        self.profile = scraper.read_json(scraper.ROOT / "fixtures" / "match_request.json")
        self.summary = catalog.ingest(self.db, self.seed, "fixtures")

    def test_idempotent_seed_and_different_cohorts(self):
        self.assertEqual(self.summary["new"], 5)
        second = scraper.scrape(self.registry, clock=AS_OF, previous=catalog.cached_sources(self.db))
        report = catalog.ingest(self.db, second)
        self.assertEqual(report["unchanged_pages"], 4)
        self.assertEqual(len(catalog.collect(self.db)), 5)
        self.assertEqual(len(catalog.evidence_history(self.db, GLOBAL)), 1)
        self.assertEqual(len(catalog.evidence_history(self.db, CLOSED)), 1)
        coverage = catalog.coverage(self.db, self.registry)
        self.assertEqual(coverage["live"]["ID"]["checked_sources"], 0)
        self.assertEqual(coverage["offline_fixture"]["ID"]["checked_sources"], 2)

    def test_indonesia_pilot_changes_only_evidence_backed_match(self):
        initial = catalog.put_matches(self.db, self.profile)
        self.assertEqual(ids(initial, "shortlist"), {GLOBAL, INVESTOR})
        self.assertIn(PILOT, ids(initial, "needs_verification"))
        self.profile["profile"]["confirmed_project_markets"] = ["ID"]
        result = catalog.put_matches(self.db, self.profile)
        self.assertEqual(ids(result, "shortlist"), {GLOBAL, INVESTOR, PILOT})
        self.assertIn(CLOSED, ids(result, "excluded"))
        match = next(item for item in result["shortlist"] if item["id"] == PILOT)
        self.assertEqual(match["evidence"]["project"]["language"], "id")
        self.assertTrue(any("rule matches ID" in item["reason"] for item in match["why"]))
        self.assertTrue(any("only part" in item["reason"] for item in match["why"]))
        investor = next(item for item in result["shortlist"] if item["id"] == INVESTOR)
        self.assertEqual(investor["investor_availability"], "unknown")

    def test_refresh_history_and_partial_failure(self):
        changed = copy.deepcopy(self.seed)
        row = changed["sources"][0]
        row["source_hash"] = "new-version"
        row["records"][0]["claims"]["intake"]["value"]["closes_on"] = "2027-07-05"
        changed["sources"] = [row, {"source": changed["sources"][1]["source"],
                                    "url": changed["sources"][1]["url"], "outcome": "failed",
                                    "error": "Simulated timeout"}]
        before = catalog.cached_sources(self.db)[changed["sources"][1]["url"]]
        result = catalog.ingest(self.db, changed)
        self.assertEqual(result["changed"], 1)
        self.assertTrue(result["partial"])
        self.assertEqual(len(catalog.evidence_history(self.db, GLOBAL)), 2)
        self.assertEqual(catalog.cached_sources(self.db)[changed["sources"][1]["url"]], before)

    def test_old_not_modified_response_cannot_refresh_new_snapshot(self):
        update = copy.deepcopy(self.seed)
        row = update["sources"][0]
        old_hash = row["source_hash"]
        row["source_hash"] = "newer-version"
        row["checked_at"] = (AS_OF + timedelta(minutes=1)).isoformat()
        update["sources"] = [row]
        catalog.ingest(self.db, update)
        update["sources"] = [{"source": row["source"], "url": row["url"], "outcome": "not_modified",
                              "expected_hash": old_hash, "checked_at": (AS_OF + timedelta(minutes=2)).isoformat()}]
        catalog.ingest(self.db, update)
        self.assertEqual(catalog.cached_sources(self.db)[row["url"]]["checked_at"], row["checked_at"])

    def test_ambiguous_and_stale_deadlines(self):
        claim = copy.deepcopy(catalog.collect(self.db, GLOBAL)[0]["evidence"]["intake"])
        cutoff = catalog.parse_instant("2027-06-30T15:59:00+00:00")
        claim["checked_at"] = (cutoff - timedelta(hours=1)).isoformat()
        self.assertEqual(catalog.application_state(claim, cutoff - timedelta(minutes=1)), "open")
        self.assertEqual(catalog.application_state(claim, cutoff), "closed")
        claim["value"]["cutoff"] = None
        self.assertEqual(catalog.application_state(claim, cutoff), "unknown")
        self.assertEqual(catalog.application_state(claim, AS_OF + timedelta(days=10)), "unknown")

    def test_bad_currency_and_nonverbatim_evidence_are_held(self):
        with self.assertRaisesRegex(ValueError, "currency"):
            scraper.claim_value("funding", {"min": 100000, "max": None})
        source = self.registry[0]
        data = [{"program_id": "test", "type": "grant",
                 "claims": {"name": {"value": "Invented", "excerpt": "Invented quote"}}}]
        record = scraper.extracted(data, source, source["url"], AS_OF.isoformat(), "hash", "Actual text")[0]
        self.assertNotIn("name", record["claims"])
        self.assertTrue(any("Excerpt missing" in item for item in record["issues"]))

    def test_http_routes(self):
        class Connection:
            def __init__(self, request):
                self.reader = io.BytesIO(request)
                self.output = bytearray()

            def makefile(self, mode, *args):
                if mode != "rb":
                    raise AssertionError(mode)
                return self.reader

            def sendall(self, data):
                self.output.extend(data)

        def request(line, payload=None):
            body = json.dumps(payload).encode() if payload is not None else b""
            data = (line + f" HTTP/1.0\r\nContent-Type: application/json\r\n"
                    f"Content-Length: {len(body)}\r\n\r\n").encode() + body
            connection = Connection(data)
            catalog.handler(self.path)(connection, ("127.0.0.1", 12345), None)
            headers, response = bytes(connection.output).split(b"\r\n\r\n", 1)
            return int(headers.split()[1]), json.loads(response)

        status, page = request("GET /opportunities?type=grant&limit=1")
        self.assertEqual((status, len(page["items"]), page["total"]), (200, 1, 3))
        status, detail = request("GET /opportunities/" + GLOBAL)
        self.assertEqual((status, len(detail["history"])), (200, 1))
        status, matches = request("POST /matches", self.profile)
        self.assertEqual(status, 200)
        self.assertIn(GLOBAL, ids(matches, "shortlist"))
        self.assertEqual(request("GET /opportunities?limit=0")[0], 400)

    @patch.object(scraper.Fetcher, "fetch")
    def test_live_extraction_and_independent_review_with_fake_provider(self, fetch):
        url = "https://funder.example/program"
        source = dict(self.registry[0], url=url, id="test", funder_id="test")
        source.pop("fixture")
        text = "Example Funder awards a local grant."
        fetch.return_value = (f"<p>{text}</p>".encode(), {})
        raw = [{"program_id": "grant", "type": "grant",
                "claims": {field: {"value": "Example Funder", "excerpt": text}
                           for field in ("name", "funder")}}]

        def provider(instructions, data):
            if instructions == scraper.EXTRACT:
                return {"records": raw}, set(), {"total_tokens": 10}
            self.assertEqual(instructions, scraper.REVIEW)
            return {"approved": [{"id": "test:grant:evergreen", "fields": ["funder"]}]}, set(), {"total_tokens": 5}

        report = scraper.scrape([source], provider=provider, live=True, clock=AS_OF)
        record = report["sources"][0]["records"][0]
        self.assertEqual(report["provider_usage"]["total_tokens"], 15)
        self.assertTrue(record["claims"]["funder"]["verified"])
        self.assertFalse(record["claims"]["name"]["verified"])

    def test_extracts_real_text_pdf(self):
        try:
            document, records, links = scraper.parse_document(text_pdf(), "pdf")
        except ValueError as error:
            if str(error) == "Text PDFs require Poppler pdftotext or pypdf":
                self.skipTest(str(error))
            raise
        self.assertEqual((document, records, links), ("Funding terms", None, []))


if __name__ == "__main__":
    unittest.main()
