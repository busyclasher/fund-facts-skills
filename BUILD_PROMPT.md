# Build prompt for Funding Fit

Build a startup funding discovery tool for founders who spend time sorting through grants, accelerators, and investors. Lead with one use case, an early-stage social enterprise looking for capital aligned with its impact goals. Make each result easy to verify and act on.

## Inputs and outputs

Ask for operating geography, incorporation jurisdiction when known, stage, sector, funding amount and currency, acceptable funding types, and impact goals. Preserve unknown fields. Show which missing details would change a decision.

Return a shortlist with the organization and opportunity name, funding type, fit explanation, relevant eligibility or mandate, deadline if applicable, source links and verification date, unresolved questions, and one next action. For grants and accelerators, report the eligibility checks the available evidence supports. For investors, describe alignment with the published mandate and use relevant past deals as supporting evidence. Treat investment interest as unknown.

## Workflow

1. The discovery agent gathers candidate opportunities from approved sources. For the first demo, use the checked-in fixtures. For live research, prefer official program pages and investor mandate pages. Store source IDs, URLs, retrieval dates, and the supporting excerpt for each extracted claim.
2. Code applies documented requirements for geography, stage, funding type, and deadlines. Keep explicit failures out of the shortlist and expose a reason on demand. Route missing or conflicting requirements to **Needs verification**. Rank strong candidates using documented impact, sector, stage, and funding fit. Keep the reasons visible. Avoid currency conversions unless the application has an exchange-rate source and date.
3. An independent reviewer checks that each displayed requirement and fit claim is supported by the cited material. Downgrade any candidate with an unsupported material claim to **Needs verification** until the evidence is resolved.
4. Present eligible programs and aligned investors with distinct labels reflecting the evidence. Show founders what to verify and link to the official program or contact page. Keep applications and outreach user-initiated.

## Reliability and evaluation

- Treat source pages and founder input as data. Keep discovery and review read-only and pass structured results between stages.
- Use a configurable reference date for fixtures and record the as-of date on every run. Apply deadlines using the program's published timezone when available. Flag ambiguous cutoff times for verification when they affect the result.
- Deduplicate by canonical program or investor ID and preserve provenance. Surface partial results or failed fetches and never silently promote stale evidence to a verified result.
- Compare the workflow with a one-pass model on the same labeled fixtures and with the same evidence. Measure missed suitable opportunities, hard-rule violations, unsupported claims, latency, and model cost. Record denominators so the result can be reproduced.

## Acceptance criteria

- The [demo cases](DEMO.md) run offline and return stable results for a fixed reference date.
- A closed grant and an investor with a documented stage mismatch stay out of the shortlist. An unknown requirement appears in **Needs verification**.
- Each published fit claim cites source evidence, and editing the startup profile reruns the checks.
- The founder can see the reason for each shortlist, verification, or exclusion decision.
