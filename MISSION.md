# Mission: Build and explain a Thai AP review demo

## Why
Use GitHub Copilot and Microsoft Foundry to turn the workshop's synthetic invoice-review scenario into a working demo. Be able to explain each step, trace its evidence, and distinguish AI assistance from deterministic rules and human decisions.

## Success looks like
- Fork this repository, create a Codespace on `main`, install dependencies and pass Lab 1's offline checks.
- Run extraction, policy search and read-only Text2SQL, then inspect the evidence rather than trusting an answer alone.
- Build and explain the React frontend, FastAPI backend and shared workshop helpers in Lab 3.
- Explain how Foundry agents and Agent Framework workflows connect tools, routing and human review.
- Show where an invoice value came from, what it was compared with and which existing rule determined the outcome.

## Constraints
- Follow the five labs and their timeboxes; teach one small, practical concept at a time.
- Keep explanations concise and easy to scan, with runnable examples and simple text diagrams.
- Use synthetic fixtures only. Azure calls may incur charges; prefer offline checks when they prove the same point.
- Only `verify_invoice` determines outcome codes. The demo never approves, pays or writes to the AP database.

## Out of scope
- Production deployment, real customer data and financial-system integration.
- Inventing client rules, acceptance thresholds or confirmed reconciliation from workshop fixtures.
