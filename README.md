# fund-facts-skills
Fund jargon? simple finance made clear and actionable. Using different agents and skill-sets evolving to improve access to research into investment funds for startups.

## Funding Fit

AI that finds funding your startup could qualify for and shows you why.

Enter your company's geography, stage, sector, funding target, and optional impact goals. Funding Fit searches public sources for angels, VCs, and other relevant backers, checks documented requirements, and ranks the opportunities with links to the evidence. See which backers accept pitches publicly, what signals they have published recently, and what you still need to verify.

- [Build prompt](BUILD_PROMPT.md) specifies live discovery, evidence checks, ranking, and refresh.
- [Demo scenario](DEMO.md) gives a reproducible social enterprise example using fictional sources.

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
