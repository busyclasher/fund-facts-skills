# fund-facts-skills
Fund jargon? simple finance made clear and actionable. Using different agents and skill-sets evolving to improve access to research into investment funds for startups.

## Funding Fit

AI that finds funding your startup could qualify for and shows you why.

Enter your company's geography, stage, sector, funding target, and optional impact goals. Funding Fit searches public sources for angels, VCs, and other relevant backers, checks documented requirements, and ranks the opportunities with links to the evidence. See which backers accept pitches publicly, what signals they have published recently, and what you still need to verify.

### Run the terminal prototype

Use Python 3.10 or newer. There are no package dependencies.

```sh
python3 funding_fit.py demo
python3 funding_fit.py demo --types grant --json
python3 -m unittest -v
```

For live discovery, copy [the sample profile](fixtures/profile.json), edit the public company fields, and set `OPENAI_API_KEY` in your environment. Then run:

```sh
python3 funding_fit.py live --profile path/to/profile.json
```

Rerun the command to refresh. Add `--json` for structured output and `--model` to override the default OpenAI model. The profile uses plain tags such as `Singapore`, `Southeast Asia`, and `pre-seed`. Include both your country and any applicable region so those terms can match documented mandates. Accepted funding types are `angel`, `vc`, `grant`, and `accelerator`.

The live run searches public sources by funding type, then uses a separate model call to review the cited evidence in each batch. Python applies the stage and geography checks, ranks supported matches, and reports coverage gaps. Live mode sends the public profile fields to the OpenAI API. [OpenAI web search documentation](https://developers.openai.com/api/docs/guides/tools-web-search)

The offline demo uses fictional sources and can run without credentials. It tests the shortlist and evidence gates. The model-based baseline and live quality and cost measurements are pending.

## Run the scraper and catalog

The funding catalog keeps source versions in a local SQLite database. Seed it with fictional opportunities and run the cross-border example:

```sh
python3 catalog.py seed
python3 catalog.py match --input fixtures/match_request.json
python3 catalog.py coverage
python3 -m unittest -v
```

The demo has a fixed 15 June 2027 reference date. Copy the match request and move `ID` from `planned_project_markets` to `confirmed_project_markets` to see the Indonesia pilot grant move onto the shortlist. The global grant and regional VC remain on the shortlist. The earlier, closed intake remains a separate record.

### Read API

Start the server with `python3 catalog.py serve`. It binds to `127.0.0.1:8080` by default. Refresh and import are local operator commands.

```sh
curl 'http://127.0.0.1:8080/opportunities?type=grant&market=SG&limit=10'
curl 'http://127.0.0.1:8080/opportunities/global-food:food-access:2027-june'
curl -H 'Content-Type: application/json' --data-binary @fixtures/match_request.json \
  http://127.0.0.1:8080/matches
```

The list supports `type`, `market`, `stage`, `status`, `limit`, and `offset`. Opportunity detail includes the last 30 evidence versions. Matching evaluates the current catalog snapshot using the supplied `as_of` for deadlines and freshness. It does not reconstruct a historical snapshot from that date. Founder profiles are transient. The default database is `.funding-fit.sqlite3`. Use `--db path/to/catalog.sqlite3` to select another file.

### Sources and refresh

```sh
python3 scraper.py sources
python3 scraper.py scrape > /tmp/funding-fit-handoff.jsonl
python3 catalog.py import --input /tmp/funding-fit-handoff.jsonl
python3 catalog.py runs
```

To add a source, copy an entry in [the source registry](fixtures/sources.json), use its reviewed public URL, and fill in the owner, market coverage, language, parser, and refresh interval. For multiple URLs representing the same funder, reuse its `funder_id` and configure `program_aliases` if the sources use different programme names. The public registry includes sources for Indonesia, Malaysia, Vietnam, the Philippines, Thailand, regional Southeast Asia, and global programmes. Registry coverage tracks reviewed entry points. Run coverage separately reports which sources have actually been fetched and yielded verified records.

Set `OPENAI_API_KEY` to run the optional live steps:

```sh
python3 scraper.py discover --live --scope ID
python3 catalog.py refresh --scope MY --budget 12
```

Discovery proposes source URLs for operator review. Refresh uses existing registry entries, tracks checked pages and partial failures, and keeps prior evidence if a fetch fails. The fetcher supports HTML, structured JSON, feeds, and readable PDFs. PDF text extraction needs Poppler's `pdftotext` or the optional `pypdf` package. Scanned PDFs and browser-only sources need a separate adapter. Credentialed live discovery and refresh have not been verified in this workspace.

The scraper handoff is one versioned JSON object per run. It includes run timestamps, provider usage, per-page outcomes, and any extracted opportunities with their claim-level sources. SQLite stores stable funder and opportunity IDs, source pages, reviewed evidence versions, current links, and run summaries. Re-running the same fixture import does not duplicate opportunities or evidence versions.
