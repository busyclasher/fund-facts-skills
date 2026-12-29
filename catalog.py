"""Persist source history and serve explainable funding matches."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from scraper import (DEFAULT_MODEL, GEO_FIELDS, KINDS, PROGRAMS, REGIONS, ROOT, compact,
                     get_registry, iso_country, model_provider, now_utc, scrape)
from funding_fit import parsed_date, read_json, tags

DATABASE = ROOT / ".funding-fit.sqlite3"
MIGRATIONS = (
    """
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL,
        scope TEXT,
        summary TEXT NOT NULL
    );
    CREATE TABLE pages (
        url TEXT PRIMARY KEY,
        source_id TEXT NOT NULL,
        markets TEXT NOT NULL,
        checked_at TEXT,
        source_hash TEXT,
        state TEXT NOT NULL
    );
    CREATE TABLE funders (id TEXT PRIMARY KEY);
    CREATE TABLE opportunities (
        id TEXT PRIMARY KEY,
        funder_id TEXT NOT NULL REFERENCES funders(id),
        program_id TEXT NOT NULL,
        cohort TEXT NOT NULL,
        type TEXT NOT NULL,
        UNIQUE(funder_id, program_id, cohort)
    );
    CREATE TABLE evidence_versions (
        id INTEGER PRIMARY KEY,
        opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
        page_url TEXT NOT NULL REFERENCES pages(url),
        run_id INTEGER NOT NULL REFERENCES jobs(id),
        fingerprint TEXT NOT NULL,
        record TEXT NOT NULL
    );
    CREATE INDEX version_history ON evidence_versions(opportunity_id, page_url, id);
    CREATE TABLE current_evidence (
        opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
        page_url TEXT NOT NULL REFERENCES pages(url),
        version_id INTEGER NOT NULL REFERENCES evidence_versions(id),
        present INTEGER NOT NULL DEFAULT 1 CHECK (present IN (0, 1)),
        PRIMARY KEY (opportunity_id, page_url)
    );
    """,
)


def migrate(path):
    # Serialize schema changes with the same write lock used for ingestion.
    with closing(sqlite3.connect(path, isolation_level=None, timeout=15)) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("PRAGMA user_version").fetchone()[0]
        if current > len(MIGRATIONS):
            raise ValueError("Database schema is newer than this application")
        for version in range(current, len(MIGRATIONS)):
            for statement in MIGRATIONS[version].split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {version + 1}")
        db.commit()


def connect(path):
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def cached_sources(db):
    return {row["url"]: json.loads(row["state"]) for row in db.execute("SELECT url, state FROM pages")}


def stable_fingerprint(record):
    normalized = {
        **record, "claims": {field: {key: value for key, value in claim.items()
                                     if key not in {"retrieved_at", "source_hash"}}
                             for field, claim in record["claims"].items()},
    }
    return hashlib.sha256(compact(normalized).encode()).hexdigest()


def update_page(db, result, run_id, summary):
    source, url = result["source"], result["url"]
    outcome = result["outcome"]
    if outcome == "failed":
        summary["failed"] += 1
        summary["errors"].append({"source": source["id"], "markets": source["markets"], "error": result["error"]})
        return
    if outcome == "cached":
        summary["cached"] += 1
        return
    if outcome == "not_modified":
        checked_at = result["checked_at"]
        count = db.execute("UPDATE pages SET checked_at = ?, state = json_set(state, '$.checked_at', ?) "
                           "WHERE url = ? AND checked_at <= ? AND source_hash = ?",
                           (checked_at, checked_at, url, checked_at, result["expected_hash"])).rowcount
        summary["unchanged_pages"] += count
        return

    checked_at = result["checked_at"]
    state = {key: result[key] for key in ("checked_at", "source_hash", "children", "If-None-Match", "If-Modified-Since")}
    existing = db.execute("SELECT checked_at FROM pages WHERE url = ?", (url,)).fetchone()
    if existing and existing["checked_at"] > checked_at:
        summary["superseded_pages"] += 1
        return
    db.execute(
        "INSERT INTO pages VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(url) DO UPDATE SET "
        "source_id = excluded.source_id, markets = excluded.markets, checked_at = excluded.checked_at, "
        "source_hash = excluded.source_hash, state = excluded.state",
        (url, source["id"], compact(source["markets"]), checked_at, result["source_hash"], compact(state)),
    )
    prior_ids = {row["opportunity_id"] for row in db.execute(
        "SELECT opportunity_id FROM current_evidence WHERE page_url = ? AND present = 1", (url,))}
    new_ids = set()
    for record in result["records"]:
        identity = record["id"]
        if identity in new_ids:
            raise ValueError(f"Duplicate opportunity ID on source page: {identity}")
        new_ids.add(identity)
        db.execute("INSERT OR IGNORE INTO funders VALUES (?)", (record["funder_id"],))
        created = db.execute("INSERT OR IGNORE INTO opportunities VALUES (?, ?, ?, ?, ?)",
                             (identity, record["funder_id"], record["program_id"],
                              record["cohort"] or "", record["type"])).rowcount
        prior = db.execute(
            "SELECT v.fingerprint, c.present FROM current_evidence c "
            "JOIN evidence_versions v ON v.id = c.version_id "
            "WHERE c.opportunity_id = ? AND c.page_url = ?", (identity, url),
        ).fetchone()
        fingerprint = stable_fingerprint(record)
        if prior and prior["fingerprint"] == fingerprint and prior["present"]:
            summary["unchanged"] += 1
            continue
        version = db.execute("INSERT INTO evidence_versions(opportunity_id,page_url,run_id,fingerprint,record) "
                             "VALUES (?, ?, ?, ?, ?)", (identity, url, run_id, fingerprint, compact(record))).lastrowid
        db.execute("INSERT INTO current_evidence VALUES (?, ?, ?, 1) ON CONFLICT(opportunity_id,page_url) "
                   "DO UPDATE SET version_id = excluded.version_id, present = 1", (identity, url, version))
        summary["new" if created else "changed"] += 1
    removed = prior_ids - new_ids
    db.executemany("UPDATE current_evidence SET present = 0 WHERE page_url = ? AND opportunity_id = ?",
                   ((url, identity) for identity in removed))
    summary["removed_from_source"] += len(removed)


def ingest(db, report, scope=None):
    if not isinstance(report, dict) or report.get("schema_version") != 1 or not isinstance(report.get("sources"), list):
        raise ValueError("Expected a version 1 scraper handoff")
    summary = dict.fromkeys(("new", "changed", "unchanged", "cached", "unchanged_pages",
                             "superseded_pages", "failed", "removed_from_source"), 0)
    summary["errors"] = []
    summary["attempted"] = len(report["sources"])
    summary["scope_sources"] = sorted({result["source"]["id"] for result in report["sources"]})
    summary["provider_usage"] = report.get("provider_usage", {})
    with db:
        db.execute("BEGIN IMMEDIATE")
        run_id = db.execute("INSERT INTO jobs(started_at, finished_at, scope, summary) VALUES (?, ?, ?, '{}')",
                            (report["started_at"], report["finished_at"], scope)).lastrowid
        for index, result in enumerate(report["sources"]):
            before = {**summary, "errors": list(summary["errors"])}
            db.execute("SAVEPOINT source_page")
            try:
                update_page(db, result, run_id, summary)
            except (KeyError, TypeError, ValueError, sqlite3.IntegrityError) as error:
                db.execute("ROLLBACK TO source_page")
                summary = before
                summary["failed"] += 1
                summary["errors"].append({"source": result.get("source", {}).get("id", index),
                                          "error": str(error)})
            finally:
                db.execute("RELEASE source_page")
        summary["partial"] = bool(summary["failed"])
        db.execute("UPDATE jobs SET summary = ? WHERE id = ?", (compact(summary), run_id))
    return {"run_id": run_id, **summary}


def collect(db, identity=None):
    query = """
        SELECT o.*, c.present, v.record, v.run_id, p.checked_at, p.url AS page_url
        FROM opportunities o JOIN current_evidence c ON c.opportunity_id = o.id
        JOIN evidence_versions v ON v.id = c.version_id JOIN pages p ON p.url = c.page_url
    """
    rows = db.execute(query + (" WHERE o.id = ?" if identity else "") + " ORDER BY o.id, p.url",
                      (identity,) if identity else ())
    catalog = {}
    for row in rows:
        item = catalog.setdefault(row["id"], {
            "id": row["id"], "type": row["type"], "funder_id": row["funder_id"],
            "program_id": row["program_id"], "cohort": row["cohort"] or None,
            "evidence": {}, "source_claims": {}, "issues": [], "sources": [],
        })
        item["sources"].append({"url": row["page_url"], "checked_at": row["checked_at"],
                                "present": bool(row["present"]), "review_run_id": row["run_id"]})
        if not row["present"]:
            continue
        version = json.loads(row["record"])
        item["issues"].extend(version["issues"])
        for field, claim in version["claims"].items():
            item["source_claims"].setdefault(field, []).append(
                {**claim, "checked_at": row["checked_at"], "review_run_id": row["run_id"]})
    for item in catalog.values():
        if not any(source["present"] for source in item["sources"]):
            item["issues"].append("Opportunity disappeared from its last source")
        for field, claims in item["source_claims"].items():
            approved = [claim for claim in claims if claim["verified"]]
            if len({compact(claim["value"]) for claim in approved}) > 1:
                item["issues"].append(f"Conflicting official evidence for {field}")
            elif approved:
                item["evidence"][field] = max(approved, key=lambda claim: claim["checked_at"])
        identity_terms = item["evidence"]
        item["name"] = identity_terms.get("name", {}).get("value")
        item["funder"] = identity_terms.get("funder", {}).get("value")
    return list(catalog.values())


def evidence_history(db, identity):
    return [dict(row) | {"record": json.loads(row["record"])} for row in db.execute(
        "SELECT id, page_url, run_id, record FROM evidence_versions WHERE opportunity_id = ? "
        "ORDER BY id DESC LIMIT 30", (identity,))]


def profile_from(raw):
    if not isinstance(raw, dict):
        raise ValueError("Profile must be an object")
    profile = {}
    for key in ("operating_markets", "confirmed_project_markets", "planned_project_markets"):
        values = raw.get(key, [])
        if not isinstance(values, list):
            raise ValueError(f"{key} needs an array of country codes")
        profile[key] = {iso_country(value.upper()) for value in tags(values)}
    for key in ("sectors", "impact", "funding_types", "milestones"):
        profile[key] = set(tags(raw.get(key, [])))
    if not profile["funding_types"] or profile["funding_types"] - KINDS:
        raise ValueError("Provide supported funding_types")
    for key in ("stage", "incorporation", "legal_structure", "currency"):
        value = raw.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"Invalid {key}")
        profile[key] = value.strip().casefold() if value else None
    if profile["incorporation"]:
        profile["incorporation"] = iso_country(profile["incorporation"].upper())
    if profile["currency"] and (len(profile["currency"]) != 3 or not profile["currency"].isascii()
                                or not profile["currency"].isalpha()):
        raise ValueError("Currency must use a three-letter code")
    amount = raw.get("target_amount")
    if amount is not None and (type(amount) is not int or amount <= 0 or not profile["currency"]):
        raise ValueError("target_amount must be a positive integer with a currency")
    profile["target_amount"] = amount
    return profile


def rule_markets(rule):
    return set(rule["countries"]).union(*(REGIONS[region] for region in rule["regions"]))


def parse_instant(value):
    if not value:
        return now_utc()
    if not isinstance(value, str):
        raise ValueError("as_of must be an ISO datetime with a UTC offset")
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("as_of must include a UTC offset")
    return instant.astimezone(timezone.utc)


def application_state(claim, instant):
    if not claim:
        return "unknown"
    terms = claim["value"]
    status = terms["status"]
    if status == "closed":
        return "closed"
    zone = terms["timezone"]
    local = instant.astimezone(ZoneInfo(zone)) if zone else instant
    opens, closes = parsed_date(terms["opens_on"]), parsed_date(terms["closes_on"])
    if closes:
        if zone and terms["cutoff"]:
            cutoff = datetime.combine(closes, time.fromisoformat(terms["cutoff"]), local.tzinfo)
            if local >= cutoff:
                return "closed"
        elif zone and local.date() > closes or not zone and instant.date() > closes + timedelta(days=1):
            return "closed"
        elif zone and local.date() == closes or not zone and abs((instant.date() - closes).days) <= 1:
            return "unknown"
    if opens and local.date() < opens:
        return "upcoming"
    if opens and not zone and abs((instant.date() - opens).days) <= 1:
        return "unknown"
    age = instant - parse_instant(claim["checked_at"])
    if not timedelta() <= age <= timedelta(days=7):
        return "unknown"
    if status == "open" and not closes:
        return "unknown"
    return status


def matching(item, profile, instant):
    fields = {field: claim for field, claim in item["evidence"].items()
              if parse_instant(claim["retrieved_at"]) <= instant}
    value = lambda field, default=None: fields.get(field, {}).get("value", default)
    reasons, missing, excluded = [], list(item["issues"]), []
    score = 0

    def reason(field, text, points=0):
        nonlocal score
        score += points
        reasons.append({"field": field, "reason": text, "points": points,
                        "source": fields.get(field, {}).get("url")})

    if item["type"] not in profile["funding_types"]:
        excluded.append({"field": "type", "reason": "Funding type was not requested"})
    if not {"name", "funder"} <= fields.keys():
        missing.append("Verify opportunity and funder identity")
    if not GEO_FIELDS.intersection(fields):
        missing.append("Verify geographic eligibility")
    geography_inputs = {
        "incorporation": {profile["incorporation"]} - {None},
        "operating": profile["operating_markets"],
        "project": profile["confirmed_project_markets"],
    }
    for field, provided in geography_inputs.items():
        rule = value(field)
        if not rule:
            continue
        if rule["mode"] == "unrestricted":
            reason(field, f"No published {field} restriction")
            continue
        allowed = rule_markets(rule)
        overlap = allowed & provided
        if overlap:
            reason(field, f"Published {field} rule matches {', '.join(sorted(overlap))}", 2)
        elif field == "project" or not provided:
            detail = f"Confirm a {field} location in {', '.join(sorted(allowed))}"
            if field == "project" and allowed & profile["planned_project_markets"]:
                detail += "; planned markets do not yet satisfy this rule"
            missing.append(detail)
        else:
            excluded.append({"field": field, "reason": f"Published {field} restriction requires "
                             f"{', '.join(sorted(allowed))}", "source": fields[field]["url"]})

    for field, profile_field in (("stages", "stage"), ("legal_structures", "legal_structure")):
        allowed = value(field, [])
        actual = profile[profile_field]
        if allowed and actual in allowed:
            reason(field, f"Published {profile_field.replace('_', ' ')} matches", 2)
        elif allowed and actual:
            excluded.append({"field": field, "reason": f"Published requirements are {', '.join(allowed)}",
                             "source": fields[field]["url"]})
        elif allowed:
            missing.append(f"Confirm founder {profile_field.replace('_', ' ')}")
    if item["type"] not in PROGRAMS and not value("stages"):
        missing.append("Verify the published investment stage")
    requirements = set(value("milestones", [])) - profile["milestones"]
    if requirements:
        missing.append(f"Confirm required milestones: {', '.join(sorted(requirements))}")
    for field in ("sectors", "impact"):
        overlap = profile[field] & set(value(field, []))
        if overlap:
            reason(field, f"Published focus matches {', '.join(sorted(overlap))}", 3)

    state = application_state(fields.get("intake"), instant)
    if item["type"] in PROGRAMS:
        if state == "closed":
            excluded.append({"field": "intake", "reason": "Published intake is closed",
                             "source": fields["intake"]["url"]})
        elif state == "unknown":
            missing.append("Verify application status and any deadline cutoff")
        elif state in {"open", "rolling"}:
            reason("intake", f"Published intake is {state}", 2)
    signal = value("signal")
    availability = "unknown"
    if signal:
        signal_age = instant - parse_instant(fields["signal"]["checked_at"])
        days = (instant.date() - parsed_date(signal["date"])).days
        if signal["kind"] == "open_pitch" and 0 <= days <= 30 and timedelta() <= signal_age <= timedelta(days=7):
            availability = "published_pitch_open"
            reason("signal", f"Official pitch route was reported open on {signal['date']}", 2)
        elif signal["kind"] != "open_pitch" and 0 <= days <= 365:
            reason("signal", f"Published {signal['kind'].replace('_', ' ')} on {signal['date']}", 1)
    funding, target = value("funding"), profile["target_amount"]
    if value("cash") is False:
        reason("cash", "Published support is non-cash")
    if funding and target and profile["currency"] == funding["currency"].lower():
        low, high = funding["min"], funding["max"]
        if high is not None and target > high:
            reason("funding", "Published maximum covers only part of the target")
        elif low is not None and target < low:
            reason("funding", "Target is below the published minimum")
        else:
            reason("funding", "Target fits the published range or bound", 2)
    elif funding and target:
        reason("funding", "Published amount uses a different currency")
    return {
        **{key: item[key] for key in ("id", "type", "cohort")},
        "name": value("name"), "funder": value("funder"), "evidence": fields,
        "status": "excluded" if excluded else "needs_verification" if missing else "shortlist",
        "intake_status": state, "investor_availability": availability, "score": score,
        "why": reasons, "questions": sorted(set(missing)), "exclusions": excluded,
        "official_route": value("official_route"),
    }


def put_matches(db, body):
    if not isinstance(body, dict):
        raise ValueError("Expected an object with a profile")
    instant = parse_instant(body.get("as_of"))
    profile = profile_from(body.get("profile"))
    matches = [matching(item, profile, instant) for item in collect(db)]
    matches.sort(key=lambda item: (-item["score"], item["name"] or "", item["id"]))
    return {"as_of": instant.isoformat(), **{status: [item for item in matches if item["status"] == status]
             for status in ("shortlist", "needs_verification", "excluded")}}


def filtered(db, query):
    def arg(name, default=None):
        return query.get(name, [default])[0]

    limit, offset = int(arg("limit", 25)), int(arg("offset", 0))
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("limit must be 1–100 and offset nonnegative")
    market = iso_country(arg("market").upper()) if arg("market") else None
    stage, status, kind = (arg("stage"), arg("status"), arg("type"))
    items = []
    instant = now_utc()
    for item in collect(db):
        fields = item["evidence"]
        item["intake_status"] = application_state(fields.get("intake"), instant)
        if kind and item["type"] != kind or stage and stage.casefold() not in fields.get("stages", {}).get("value", []):
            continue
        if status and item["intake_status"] != status:
            continue
        rules = [fields[key]["value"] for key in GEO_FIELDS if key in fields]
        if market and not any(rule["mode"] == "unrestricted" or market in rule_markets(rule) for rule in rules):
            continue
        item.pop("source_claims")
        items.append(item)
    return {"items": items[offset:offset + limit], "total": len(items), "offset": offset, "limit": limit}


def handler(path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # The read API does not log request paths or founder details.
            return

        def respond(self, status, payload):
            data = compact(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlsplit(self.path)
            try:
                with closing(connect(path)) as db:
                    if url.path == "/opportunities":
                        self.respond(200, filtered(db, parse_qs(url.query)))
                    elif url.path.startswith("/opportunities/"):
                        identity = url.path.removeprefix("/opportunities/")
                        items = collect(db, identity) if identity else []
                        if items:
                            self.respond(200, {**items[0], "history": evidence_history(db, identity)})
                        else:
                            self.respond(404, {"error": "Opportunity not found"})
                    else:
                        self.respond(404, {"error": "Route not found"})
            except (TypeError, ValueError) as error:
                self.respond(400, {"error": str(error)})

        def do_POST(self):
            if urlsplit(self.path).path != "/matches":
                self.respond(404, {"error": "Route not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 32768 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Send an application/json body of at most 32 KiB")
                body = json.loads(self.rfile.read(length))
                with closing(connect(path)) as db:
                    self.respond(200, put_matches(db, body))
            except (TypeError, ValueError) as error:
                self.respond(400, {"error": str(error)})

    return Handler


def recent_runs(db):
    return [dict(row) | {"summary": json.loads(row["summary"])} for row in db.execute(
        "SELECT * FROM jobs ORDER BY id DESC LIMIT 20")]


def coverage(db, sources):
    counts = {"offline_fixture": {}, "live": {}}
    modes = {source["id"]: "offline_fixture" if source.get("fixture") else "live" for source in sources}
    for source in sources:
        for market in source["markets"]:
            cell = counts[modes[source["id"]]].setdefault(
                market, {"registered_sources": 0, "checked_sources": 0, "verified_types": {}})
            cell["registered_sources"] += 1
    checked = db.execute("SELECT source_id, markets, MAX(checked_at) AS last_checked FROM pages GROUP BY source_id")
    for row in checked:
        if row["source_id"] not in modes:
            continue
        for market in json.loads(row["markets"]):
            cell = counts[modes[row["source_id"]]].setdefault(
                market, {"registered_sources": 0, "checked_sources": 0, "verified_types": {}})
            cell["checked_sources"] += 1
            cell["last_success_at"] = max(cell.get("last_success_at", ""), row["last_checked"])
    for item in collect(db):
        if not item["name"] or not item["funder"]:
            continue
        for mode, market in {(modes[source["id"]], market) for source in sources
                             if source["funder_id"] == item["funder_id"] for market in source["markets"]}:
            types = counts[mode][market]["verified_types"]
            types[item["type"]] = types.get(item["type"], 0) + 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("migrate", "seed", "import", "refresh", "runs", "coverage", "serve", "match"))
    parser.add_argument("--db", type=Path, default=DATABASE)
    parser.add_argument("--registry", type=Path, default=ROOT / "fixtures" / "sources.json")
    parser.add_argument("--scope", help="Source ID or market code")
    parser.add_argument("--input", type=Path, help="Scraper handoff or match request JSON")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--budget", type=int, default=30)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    try:
        migrate(args.db)
        if args.command == "serve":
            with ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.db)) as server:
                print(f"Funding Fit API listening on http://127.0.0.1:{server.server_port}", flush=True)
                server.serve_forever()
            return 0
        with closing(connect(args.db)) as db:
            if args.command == "migrate":
                return 0
            if args.command == "runs":
                result = recent_runs(db)
            elif args.command in {"match", "import"}:
                if not args.input:
                    parser.error(f"{args.command} requires --input")
                body = read_json(args.input)
                result = put_matches(db, body) if args.command == "match" else ingest(db, body, args.scope)
            else:
                registry = get_registry(args.registry)
                if args.command == "coverage":
                    result = coverage(db, registry)
                else:
                    live = args.command == "refresh"
                    selected = [source for source in registry if bool(source.get("fixture")) != live
                                and (not args.scope or args.scope in source["markets"] or args.scope == source["id"])]
                    provider = model_provider(args.model)
                    if not selected or args.budget < 1 or (live and not provider):
                        parser.error("choose a valid scope and positive budget; refresh requires OPENAI_API_KEY")
                    instant = None if live else parse_instant("2027-06-15T12:00:00+00:00")
                    report = scrape(selected, live=live, budget=args.budget, previous=cached_sources(db),
                                    provider=provider, clock=instant)
                    result = ingest(db, report, args.scope)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return int(isinstance(result, dict) and bool(result.get("partial")))
    except (OSError, TypeError, KeyError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"Funding Fit catalog: {error}\n")
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
