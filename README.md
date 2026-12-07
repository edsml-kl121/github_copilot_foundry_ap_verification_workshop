# GitHub Copilot + Microsoft Foundry Workshop

Hands-on use and creation of Copilot agent harnesses for Thai AP document review with Microsoft Foundry and the Agent Framework. All Contoso invoices, policies and outcomes are synthetic.

Test changes

## Bangchak agenda

**10:00 AM-3:00 PM**, with lunch from **12:00-1:00 PM**.

| Time | Activity | Owner |
|---|---|---|
| 10:00-10:15 | Introduction and overview | Kandanai |
| 10:15-10:30 | Fabric planning | Pongsatit (Ohm) Isarankura Na Ayuthaya |
| 10:30-11:00 | GitHub/Copilot sign-in, Foundry login and [Lab 1](workshop_guideline/01_setup_lab.md) | |
| 11:00-11:25 | [Lab 2](workshop_guideline/02_capabilities_lab.md) | Kandanai; TAs: Chin, Ice |
| 11:25-11:45 | [Lab 3](workshop_guideline/03_agentdev.md), part 1 | Kandanai; TAs: Chin, Ice |
| 11:45-12:00 | Break within the lab block | |
| 12:00-1:00 | Lunch | |
| 1:00-1:25 | [Lab 3](workshop_guideline/03_agentdev.md), part 2 | Kandanai; TAs: Chin, Ice |
| 1:25-1:45 | [Lab 4](workshop_guideline/04_foundry_portal.md) | Kandanai; TAs: Chin, Ice |
| 1:45-2:15 | [Lab 5](workshop_guideline/05_agent_framework.md) | Kandanai; TAs: Chin, Ice |
| 2:15-2:30 | Break within the lab block | |
| 2:30-3:00 | Beyond the labs: buffer and client Q&A | |

Labs 1-5 take 3 hours, including the two 15-minute breaks. Set up GitHub/Copilot access and the Foundry project before the workshop.

## What the workshop involves

- Use repository instructions, invoke the `/teach` skill and custom agents, and inspect their tool activity.
- Build a Thai invoice-review app and practice using Copilot skills and agents.
- Create a Foundry policy agent and visualize Agent Framework graph routing, human review and multi-agent handoffs.

Only the workshop rules determine invoice outcomes. The exercises do not approve invoices or make payments.

## Contoso AP Verify walking skeleton

The local app loads synthetic JSON examples (it does not read their PDFs) and checks them against an in-memory, read-only copy of the workshop database. The outcomes and thresholds are examples, not confirmed client rules. It does not approve or make payments.

Verification cards show the compared fields, source paths or database query links, rule sections and calculation inputs. JSON provenance is shown only when the submitted invoice matches a workshop fixture; a PDF-named JSON key is not OCR or page evidence. Policy page numbers are not claimed. The query panel displays the actual parameterized reads and returned rows in execution order, including empty and fallback searches. The synthetic SQLite database is not a live ERP.


Upload a PDF, PNG or JPEG (up to 10 MB) to extract invoice fields using the existing Layout + GenAI workshop API. This requires the server-side Foundry/Content Understanding configuration in `.env`; uploads are sent to those services. The temporary server copy is deleted after extraction, and the viewer retains the selected file only in the current browser session. Review and edit extracted values before verification. Sample PDFs are viewable for reference but sample values still come from JSON, not OCR.

Page evidence is shown only when the extracted value uniquely matches actual Layout text within a returned page span. Such matches are candidates, not verified field locations; ambiguous, normalized or missing values have no page claim. Images are never given PDF page numbers. Edits retain their original source separately, and any previous verification is marked stale until the current values are verified again. No AI output determines the outcome.

The Thai chat routes questions through the existing workshop intent router. Policy and historical-data questions use the existing server-side Foundry helpers; the queue summary reads the separate queue database without changing it. Its displayed ordering is a workshop aid, not a confirmed policy. Select a verified invoice or a queue item for a deterministic explanation based on verification evidence; if a saved result no longer matches the current rules, chat asks for a fresh verification instead. Chat does not retain uploaded OCR page provenance, so it identifies those fields as request data rather than claiming document pages. AI services receive the question and recent conversation; do not enter credentials or sensitive information. The assistant cannot approve, pay or write to the AP database, and its responses require human review.

The dedicated `INV-BEL-7702` view (`GET /api/four-source/INV-BEL-7702`) shows a retrospective example: PO and document JSON before payment, then recorded payment and synthetic SQL bank statement data after payment. It shows the executed queries and parameters, not bank-statement OCR or confirmed client reconciliation rules. The different date and amount types are presented for human review, not classified as errors. This paid example cannot be submitted as a new verification or queue item and does not affect verification outcomes.


With the Python dependencies installed in an existing environment (using `uv pip install --python <existing-python> -r requirements.txt`), run from the repository root:

```sh
python -m uvicorn src.backend.main:app --port 8000
```

In another terminal:

```sh
cd src/frontend
npm ci
npm run dev
```

Open the Vite URL shown in the terminal. Vite proxies `/api` to the local backend. Run the offline API tests from the repository root with `python -m unittest src.backend.test_api -v`; build the frontend with `npm run build` in `src/frontend`.

The manager dashboard and review queue are in the same workspace. After verifying an invoice, save it to the queue to track review status and notes; filter by outcome or review status and inspect outstanding checks. Queue records persist locally in `data/review_queue.sqlite3`, a separate SQLite database from the read-only, in-memory synthetic AP database. Queue updates only track review work; they do not change the AP database, approve an invoice, or execute payment. The API re-runs the workshop verification when creating a queue record, so its outcome always comes from `verify_invoice`.
