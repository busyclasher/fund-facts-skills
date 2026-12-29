# Interview demo

## Founder profile

Second Harvest Lab is a fictional Singapore social enterprise incorporated in Singapore. It helps grocery stores divert surplus produce to community kitchens. It has completed a pilot, is at pre-seed, and seeks SGD 100,000 in grants or impact-oriented equity to expand the pilot. Use 15 June 2027 as the reference date.

## Synthetic opportunities

All organizations and program terms below are fictional. The source IDs stand in for official evidence in the offline demo.

| Source ID | Opportunity | Published terms in the fixture | Expected result |
| --- | --- | --- | --- |
| G1 | Neighbourhood Impact Pilot Grant | Singapore-incorporated teams with a completed social-impact pilot. Awards up to SGD 100,000. Closes 30 June 2027. | Shortlist as a grant |
| G2 | Circular Systems Challenge | Singapore food-waste pilots. Awards up to SGD 100,000. Closed 31 May 2027. | Exclude because applications closed |
| I1 | Orchard Impact Partners | Invests in pre-seed Southeast Asian circular-economy ventures. Published initial cheque range of SGD 75,000–200,000. | Shortlist as an aligned investor |
| I3 | Fern Angel Network | Backs pre-seed Southeast Asian ventures tackling food waste. Its public pitch form is open as of 15 June 2027. Typical commitments are SGD 25,000–100,000. | Shortlist as an aligned angel network with a published pitch route |
| I2 | Common Ground Growth Fund | Backs circular-economy companies at Series B and later. | Exclude because the stage is outside the mandate |
| A1 | Civic Works Accelerator | Offers pilot funding for community ventures. Its eligibility page leaves operating geography unspecified and refers applicants to a separate handbook unavailable in the fixture. | Needs verification because geography is unknown |

## Walkthrough

1. Run `python3 funding_fit.py demo` and compare the shortlist with the expected results above. Open the evidence for the grant and both aligned investors. Show which investor explicitly accepts pitches and which only has mandate evidence.
2. Run `python3 funding_fit.py demo --types grant` to accept grants only. Both equity investors should leave the shortlist with a funding-type reason.
3. Run `python3 -m unittest test_funding_fit.FundingFitTests.test_unsupported_deadline_is_withheld` to simulate a draft with an unsupported grant deadline. The reviewer should flag the claim and withhold the candidate from the verified shortlist until the evidence is resolved.
4. Compare the results against a one-pass baseline using the same fixture evidence. Report the number of suitable candidates found, disqualified candidates surfaced, and material claims unsupported by the source.
