# Build prompt for Funding Fit

Build a founder-facing research tool that turns a company profile into a source-backed shortlist of funding opportunities. The primary flow is live discovery of angel investors, VCs, and other backers. A founder should be able to refresh a shortlist without maintaining a spreadsheet. Support both a live run and a reproducible offline demo.

## Founder inputs

Collect operating geography, incorporation jurisdiction when known, company stage, sector, target raise and currency, funding types, and optional traction and impact goals. Ask only for missing details that materially change a search or decision. Never include confidential company details in external searches without the founder's permission.

## Agent workflow

1. **Discover.** Generate targeted queries from the company profile. Search for angels, VCs, and other selected funding types across public sources. Prefer official investment theses, portfolio pages, fund announcements, application pages, and public investor statements. Use public pages and approved search or fetch APIs. Respect access rules and rate limits. Keep discovered entries when a source fails and surface coverage gaps.
2. **Extract.** Fetch sources with bounded concurrency and return typed records. Capture organization, funding type, geography, stage, thesis, published check size, application deadline where applicable, and an official contact or application route. Store a canonical source URL, retrieval date, publication date when available, and a supporting excerpt for each material claim. Deduplicate aliases and distinguish an investor firm from the funds it manages.
3. **Evaluate.** Use code to apply explicit program requirements and founder constraints. Rank investors using documented fit with stage, geography, sector or impact, funding size, and evidence of recent activity. Label missing or conflicting facts as **Needs verification**. Use a configurable as-of date. Treat a recent deal, a new fund announcement, and an explicitly open pitch form as distinct signals. Only describe a backer as accepting pitches when a current source supports that statement. A past deal supports alignment while willingness to invest remains unknown.
4. **Verify.** Have a separate reviewer check material claims against source excerpts and reconsider any placement based on stale, missing, or conflicting evidence. Keep source content in data fields and give research and review agents no application or outreach permissions.
5. **Present.** Show a ranked shortlist with why it fits, current activity and its date, what remains uncertain, source links, and the next step. Distinguish explicitly open applications from investors with thesis overlap and uncertain availability. Let the founder refresh research or edit the profile to narrow the results.

## Reliability and evaluation

- Use bounded retries, timeouts, and a per-run fetch budget. Cache fetched evidence with its retrieval date and recheck time-sensitive facts before listing a program as open. Use its published timezone when available, and flag ambiguous cutoffs when they affect the result.
- Make hard exclusions explainable and show why some results need verification. Report partial runs and sources that could not be verified. Keep applications and outreach user-initiated.
- Compare the orchestrated workflow with a one-pass model on the same evidence and labeled fixtures. Measure suitable candidates found, hard-rule violations, unsupported claims, stale signals presented as current, latency, and cost. Record denominators.

## Acceptance criteria

- A founder can enter a profile, run live discovery, inspect an evidence-backed shortlist, and refresh it.
- A sample founder can find both an aligned angel and a VC in the offline demo, alongside program outcomes that demonstrate a closed deadline and missing eligibility information.
- Research distinguishes a published pitch route from historical activity. Source dates appear beside time-sensitive claims.
- Editing the founder profile reruns filtering and ranking. A fetch failure produces a visible partial result, and the offline demo runs without credentials.
