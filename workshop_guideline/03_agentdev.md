# Lab 3: Build the review app

**Time: 45 minutes.** Build a Thai AP demo with Copilot using the repository fixtures and rules. Client-specific rules remain unconfirmed.

## The scenario in plain terms

**AP (Accounts Payable) is money going out:** paying the suppliers we buy goods and services from. It is not money customers pay us (that is Accounts Receivable, AR, and not part of this workshop). In this story, Contoso, a fictional company, is the buyer, and suppliers send Contoso bills.

Each purchase leaves a paper trail, and the app helps an AP officer check it at two moments:

| Moment | Documents | Question |
|---|---|---|
| **Before we pay** | **PO** (purchase order: what Contoso ordered and agreed to pay), **Invoice** (the supplier's bill), **Tax Invoice** (the Thai VAT document from the supplier) | Do they agree on supplier, items, quantity and amount? If not, hold the bill for a person to review instead of paying it |
| **After we pay** | **Bank Statement** (Contoso's bank account record) | Did the money we recorded as paid really leave our account, for the same amount? |

```
 Contoso ──PO──> Supplier ──Invoice + Tax Invoice──> Contoso AP
                                                         │ before payment: compare PO / Invoice / Tax Invoice
                                                         v
                                          rules (verify_invoice): APPROVED / ON HOLD / REJECTED
                                                         │ payment made by people, outside this app
                                                         v
                                          after payment: compare recorded payment with Bank Statement
```

The app only reads, compares and explains. It never approves, pays or changes the AP database; people do that. All companies, documents and amounts are synthetic.

## Plan and implement

In Copilot Chat, choose **Plan** and use this prompt:

```text
Build a local Thai AP review app based on data/requirements.md.
Read the complete requirements and follow the repository instructions.
```

Check the plan respects the repository instructions, then choose **Implement Plan**.

The fictional dialogue in `data/meeting_transcript.md` provides discovery context; it is not a real meeting transcript. The [requirements document](../data/requirements.md) adds the workshop constraints and user-provided clarifications.

## Run and explore

```bash
# Terminal 1
python -m uvicorn src.backend.main:app --host 127.0.0.1 --port 8000 --reload
# Terminal 2
cd src/frontend && npm install && npm run dev -- --host 127.0.0.1
```

Open `http://localhost:5173`. In this example, the initial app has three tabs: **ตรวจใบแจ้งหนี้** (review one invoice), **คิวผู้ตรวจทาน** (reviewer queue) and **ตัวอย่าง 4 แหล่งข้อมูล** (four-source example), plus an AP chat panel on the right. A context strip at the top reminds everyone this is AP: money Contoso pays out, checked before payment and reconciled after. File extraction and chat answers about policy use Azure; sample loading, rule checks and evidence are offline.

The images in this section show one build *before* the fleet exercise. Your generated layout may differ. The UX review can identify misleading labels or stale chat context in this initial version; the later section describes one possible improvement.

Every check should answer "where did this number come from, what was it compared with, and which rule applied" (`data/requirements.md` section 6.1).

### 1. Review one invoice

Load sample `INV-TTS-2026-118.pdf`. The outcome **ON HOLD** comes from `verify_invoice`. Below it, the app states where the invoice values came from (sample JSON, not OCR, so no page number is claimed) and which database was queried (read-only in-memory SQLite from `data/ap_database.sql`).

![Review tab: INV-TTS-2026-118 is ON HOLD with evidence for each check](../images/lab3-ap-app-current.png)

The first non-passing check opens automatically. Each row is tagged by where it came from:

| Tag | Example for the price check | Where it comes from |
| --- | --- | --- |
| ใบแจ้งหนี้ (invoice) | `lines[0].unit_price` = 1,250.00 THB | `data/invoices/ground_truth.json`, key `"INV-TTS-2026-118.pdf"` |
| ฐานข้อมูล AP (database) | `po_lines.unit_price` = 1,150.00 THB | row `po_number=PO-2026-0102, line_no=1`, query #5 |
| ค่าคำนวณ (computed) | +8.7% | formula `(invoice price - PO price) / PO price x 100` |
| เกณฑ์ในกฎ (rule constant) | 2% | `PRICE_TOLERANCE_PCT` in `src/scripts/verify.py` |

Open **ดูคำค้นฐานข้อมูล** to see the exact SQL, its parameters and the rows returned. **กฎที่ใช้** shows policy section 3.2 on page 1 of `data/Contoso_AP_Invoice_Policy.pdf`; the page is read from the PDF text, not guessed, and the link opens that page.

![Evidence card: invoice field, PO line from the database, computed difference, rule constant, real SQL and policy page](../images/lab3-evidence-provenance.png)

### 2. Edit a value

Change the first line's unit price to 1150. The field is highlighted as user-edited and a banner says the result below still belongs to the old data until you press **ตรวจตามนโยบาย** again. The chat stops using the stale result.

![Edited unit price with the out-of-date banner](../images/lab3-edited-stale.png)

### 3. Ask the chat

With a result open, ask **ทำไมรายการนี้ถูกพักไว้** (why is this on hold?). The answer repeats the same evidence as the cards: field paths, table and keys, formulas, constants and policy pages. It does not invent new numbers.

![Chat answer citing invoice fields, PO rows, formulas and policy pages](../images/lab3-chat-evidence.png)

### 4. Reviewer queue

Open **คิวผู้ตรวจทาน**. Items are sorted by a priority score (for ordering only, not an approval). The queue lives in `data/review_queue.sqlite3`, separate from the AP database. Click the top item to see its result and evidence, or ask the chat about it.

![Reviewer queue with INV-BEL-7781 at the top and its quantity evidence](../images/lab3-review-queue.png)

### 5. Four-source example

Open **ตัวอย่าง 4 แหล่งข้อมูล**. Every cell names its source: a JSON field in `data/four_source/`, or `table.column (keys)` plus the query number. Missing data shows **ไม่มีข้อมูลในแหล่งนี้** instead of a blank.

![Four-source historical review showing pre-payment documents and post-payment statement](../images/lab3-four-source-review.png)

- **Before payment:** compare PO `PO-2026-0092`, invoice `INV-BEL-7702`, and tax invoice `TAX-BEL-7702`. The PO has no customer field in the sample database (on a supplier's invoice the "customer" is Contoso, the buyer). Its THB 40,800 is before VAT; the invoice and tax invoice each show THB 43,656 including VAT. Dates describe different documents and need not be equal.
- **After payment:** recorded net payment is THB 43,248 and statement entry `BST-004` is THB 42,800, a THB 448 difference for a person to investigate. The fictional payment already includes THB 408 withholding tax (in Thailand the buyer keeps a small percentage of some payments and pays it to the Revenue Department, so the supplier receives slightly less than the invoice total).
- Separate fictional invoice and tax-invoice PDFs and their corresponding structured JSON fixtures are in `data/four_source/`. This example displays the JSON, not OCR output. Existing incoming invoice PDFs combine invoice and tax-invoice details; use them to practice CU Layout and GenAI extraction. Comparing independently uploaded invoice and tax-invoice PDFs is not provided by the supplied scripts.
- This historical case is already paid. Do not rerun it as a new invoice: the existing verifier checks invoice history for duplicates. The comparison is not a decision, and only `verify_invoice` determines an invoice outcome. No payment or AP database update occurs.

Run the local checks:

```bash
python src/scripts/check_workshop_api.py
python -m unittest discover -s src/backend -p 'test_*.py'
cd src/frontend && npm run build
```

## Use Copilot skills and agents

In Copilot Chat, open **Open Customizations** or run **Chat: Open Customizations** from the Command Palette. Inspect **Agents**, **Instructions**, **Skills**, **Tools** and **MCP Servers**.

Instructions apply by scope. The customization panel shows what is available; chat activity shows what was actually used.

With the app running, invoke `/teach` in VS Code Copilot Chat to learn the app architecture:

```text
/teach Explain the architecture of the app we built, including its frontend, backend, and verify_invoice.
```

The skill starts from [MISSION.md](../MISSION.md), [RESOURCES.md](../RESOURCES.md) and [NOTES.md](../NOTES.md) at the repository root. These define the workshop learning goal, trusted sources and teaching style. It creates lessons and learning records as you learn; review generated files before keeping or committing them.

Next, open Copilot CLI in the VS Code integrated terminal and run:

```
copilot
```

```text
/fleet In parallel, use user-experience-standin agent to review the running app and use /security-review to review the app for vulnerabilities. Additionally, add a dashboard showing payable review timelines and dates in a future calendar. Use a locally supplied dashboard reference image if available.
```

```text
Please implement the UX feedback while keeping the existing verification rules and safeguards.
```

Use `/tasks` in Copilot CLI to inspect the reviews. Check that the UX agent and security-review **skill** were actually used. `/fleet` is a Copilot CLI command, not a VS Code Chat slash command.

Review the agent's reports in `.github/ux-feedback/` and the delegated tool activity. The agent profile defines the persona, goals, output folder and three-pass review cycle. Review security findings and proposed fixes before applying them.

### Example: after the fleet exercise

The following describes one possible result after the dashboard and UX improvements. The layout, dates and totals in your generated app may differ. All records and rules shown are fictional workshop examples, not confirmed client requirements.

1. Open **ภาพรวมเจ้าหนี้**. The summary and aging chart use the recorded due dates and the selected reference date. Invoice totals include VAT and are not confirmed net outstanding balances; paid history is excluded. Select a row to inspect its dates and source.

   ![After fleet: payables overview with totals by currency and an aging chart by due date](../images/lab3-fleet-dashboard.png)

2. In **ปฏิทินติดตาม**, move to another month or select a date. Due dates from the fixtures and manually planned review dates are different markers. A future month can be empty: the app does not invent future invoices. To try a personal plan, select an item, choose a review date and select **บันทึกแผนตรวจทาน**. The plan stays in this browser; it does not change the due date, AP database, verification result or payment.

   ![After fleet: payable list with filters beside the follow-up calendar of due dates and review plans](../images/lab3-fleet-calendar.png)

3. Open **คิวผู้ตรวจทาน** and select an item. The card shows the priority score, amount, due date and grouped reasons. For `INV-CMP-2026-0057`, the failed bank-account check states that the account does **not** match the vendor record. The selected queue item is also the chat context; no item-specific prompt is shown for general chat.

   ![After fleet: reviewer queue with score, amount, due date and reasons; INV-CMP-2026-0057 shows the bank-account mismatch](../images/lab3-fleet-queue.png)

In **ตรวจใบแจ้งหนี้**, the original document can be opened beside the editable fields when there is room. Open **ดูหลักฐาน** and **รายละเอียดทางเทคนิค** to inspect comparisons, provenance and SQL; loading sample JSON is still not OCR. The renamed **ตัวอย่างเทียบหลังจ่าย (ดูประกอบเท่านั้น)** tab is a read-only, already-paid historical example, not a new payment task.

![After fleet: review tab with editable fields beside the read-only original PDF](../images/lab3-fleet-review.png)

**Checkpoint:** the app starts, the selected sample's rules result and evidence are shown, the dashboard separates source due dates from local review plans, the historical comparison is clearly labeled, and the offline checks pass.

Continue to [Lab 4](04_foundry_portal.md).

