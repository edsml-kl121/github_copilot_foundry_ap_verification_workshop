# Lab 5: Agent Framework workflows

**Goal:** run Agent Framework scripts, see their flows in DevUI, then try the AP Controller harness. Optionally view the workflows in the Lab 3 app afterward. The scripts show graph routing, human review, multi-agent handoff and an agent harness. **Time: 40 minutes, plus optional app integration.**

Use the Lab 3 app on a trusted local machine. The examples use fictional data. Only `verify_invoice` decides APPROVED, ON HOLD or REJECTED; AI drafts cannot approve, pay or write to the AP database.

The four-source example from Lab 3 separates **pre-payment** review of PO, invoice and tax invoice from **post-payment** review of the payment record against the bank statement. The Agent Framework workflows below assist a person; they do not themselves implement separate invoice/tax-invoice extraction or authorize payment.

## 5.1 Run the scripts and see the flow (15 minutes)

Scripts come first; embedding an agent in the app is optional and comes last. Each script builds a real Microsoft Agent Framework workflow and prints its structure as a terminal drawing before it runs, in the spirit of LangGraph's `draw_ascii()`. Use `--flow-only` to see the structure without any Azure call:

```bash
python src/scripts/07_graph_workflow.py --flow-only      # graph: verify -> approved_memo / exception_memo
python src/scripts/08_human_review.py --flow-only        # human review: one executor that pauses
python src/scripts/09_multi_agent_handoff.py --flow-only # multi-agent: Triage and specialists
```

Choose the format with `--flow ascii` (default, boxes and arrows in the terminal; a dotted line is a conditional edge), `--flow mermaid` (paste into a Mermaid viewer or a Markdown preview; it is source text, not a picture, in a terminal), `--flow dot` (Graphviz) or `--flow none`. Without `--flow-only` the script prints the flow and then runs the workflow (this needs the Foundry values in `.env`):

```bash
python src/scripts/07_graph_workflow.py INV-TTS-2026-118.pdf
python src/scripts/08_human_review.py INV-TTS-2026-118.pdf   # continue / revise <text> / cancel
python src/scripts/09_multi_agent_handoff.py "ใบแจ้งหนี้ขอเปลี่ยนบัญชีธนาคาร ต้องตรวจอะไร?"
```

Things to notice:

- The graph flow shows two conditional edges from `verify`; the rules outcome selects the branch.
- The human-review flow has no edges: the pause (`request_info`) is not an edge, so the script adds a note explaining it.
- The drawing shows only edges to the next layer; other edges (such as back to Triage) are listed under it.
- The handoff flow is the structure the framework builds for the participants. Which specialist actually answers is chosen by the model and may vary. Treat AI text as unproven until you inspect the events or a trace.

## 5.2 Open the workflows in DevUI (10 minutes)

[Agent Framework DevUI](https://github.com/microsoft/agent-framework/tree/main/python/packages/devui) is a developer sample UI that runs a workflow from a browser and shows its graph and events. It is not for production. Install the declared dependency into your existing Python environment with `uv` (never `pip`; DevUI is a pre-release package):

```bash
uv pip install --python "$(which python)" -r requirements.txt
```

Start one DevUI with all three workflows, or only the one you want:

```bash
python src/scripts/12_devui.py            # graph, human review and handoff
python src/scripts/12_devui.py graph      # or: human, handoff
python src/scripts/12_devui.py --list     # show the entities; no server and no Azure call
```

Open `http://127.0.0.1:8080`. The server binds to `127.0.0.1` only. The launcher prints a new bearer token in the terminal each run (`DevUI token ...`); paste it into the UI if asked and never share it. To reuse one token, set `DEVUI_AUTH_TOKEN` in your shell, not in frontend code. Do not expose the port. The memo and specialist agents need the Foundry values in `.env`.

Choose an entity in the UI and click **Run Workflow**. A form opens asking for the input; its help text gives an example. For `ap_graph` and `ap_human_review` write a **request sentence in Thai**, not a file name: an AI intake agent reads the sentence, looks up the sample invoice list (invoice number, vendor, PO) and picks the file. Python checks the pick against the sample list, so the model cannot choose anything else, and the rules outcome still comes only from `verify_invoice`. If the sentence does not identify an invoice, the run stops with the list of samples. An exact file name still works and skips the model. For `ap_human_review` the run then pauses and shows a "Workflow needs your input" box: its `response` field starts as `continue`; replace it with `revise <text>` or `cancel` and click **Submit Response**:

| Entity | Input | What to observe |
|---|---|---|
| `ap_graph` (1) | `ช่วยตรวจใบแจ้งหนี้ของบริษัท ไทยเทคโซลูชันส์ ก่อนจ่ายเงินหน่อย` | the intake step picks `INV-TTS-2026-118.pdf`, `verify` runs, then the conditional edge to `exception_memo`; outcome stays **ON HOLD** |
| `ap_graph` (2) | `ช่วยตรวจใบแจ้งหนี้ของบริษัท สยามเครื่องใช้สำนักงาน ว่าพร้อมจ่ายไหม` | the intake step picks `INV-SOS-2026-0415.pdf`, `verify` runs, then the conditional edge to `approved_memo`; outcome **APPROVED** |
| `ap_human_review` | `ขอตรวจใบแจ้งหนี้ INV-TTS-2026-118 ก่อนจ่ายเงิน` | the run pauses for a reviewer; answer `revise <text>`, then `continue` or `cancel` |
| `ap_handoff` (policy) | `ตามนโยบาย ถ้าผู้ขายขอเปลี่ยนบัญชีธนาคาร ต้องทำอะไรบ้าง?` | `TriageAgent` card shows `เลือกส่งต่อ: TriageAgent → PolicyAgent`; the `PolicyAgent` card shows the answer |
| `ap_handoff` (rules) | `ผลตรวจใบแจ้งหนี้ INV-TTS-2026-118.pdf เป็นอย่างไร ทำไมจึงถูกพักไว้?` | routes to `VerifierAgent`, which calls `run_three_way_match` |
| `ap_handoff` (data) | `เปรียบเทียบยอดจ่ายสุทธิกับรายการเดินบัญชีของ INV-BEL-7702` | routes to `DataAgent` (THB 43,248 paid vs THB 42,800 debit) |

Run both `ap_graph` sentences and compare the branch each one takes: the rules outcome, not the model, decides it. Try other sentences too, such as naming a vendor (`เชียงใหม่ผลิตภัณฑ์กระดาษ`) or a PO number, or a vague one (`ตรวจใบแจ้งหนี้ให้หน่อย`) to see the request refused. Which file the model picks comes from the sentence and may vary; treat it as unproven until you check the file name shown in the first step.

For `ap_handoff` the `TriageAgent` card names the specialist it chose and the specialist's card shows its answer; agents that were only given the conversation and did not answer are hidden. In DevUI the handoff run ends after the specialist answers, with no pause for a follow-up; ask another question by starting a new run (the console script `09_multi_agent_handoff.py` still lets you ask follow-ups). The model picks the route, so it may differ between runs. Under DevUI the graph and review steps show short Thai fields and plain-text results instead of nested JSON, and the start form explains the request sentence (an unclear request is rejected with the valid sample list). The data and outcome codes are the same as the console scripts. DevUI shows workflow events, not proof of correct answers. The rules outcome still comes only from `verify_invoice`.

## 5.3 Build an AP Controller with an agent harness (15 minutes)

`create_harness_agent` ([Agent Framework harness samples](https://github.com/microsoft/agent-framework/tree/main/python/samples/02-agents/harness)) wraps one agent with planning, modes, skills, background subagents, file memory and context compaction. `src/scripts/13_harness_agent.py` applies it to AP work.

### First, which money are we talking about?

A company has two money flows. **Accounts Receivable (AR)** is money coming in: customers pay us and we check it arrived. **Accounts Payable (AP)** is money going out: we pay the suppliers who sold us goods or services (materials, transport, rent). This workshop is only about AP, the money going out.

Most companies do not pay each supplier bill the moment it arrives. They collect the approved bills and pay them together in one batch on a fixed day, for example every Friday. That batch is called a **payment run**. "Can we transfer on Friday?" means: of the supplier bills due this week, which are safe to include in Friday's batch? The risks are paying the wrong amount, paying for goods we never received, or sending money to a scammer's bank account. After the transfer, AP also checks the bank statement to confirm the money actually left our account for the right amount.

```
 Customers ──pay us──> [ our company ] ──Friday payment run──> Suppliers
     (AR: money in,          │            (AP: money out,
      not this workshop)     │             this workshop)
                             v
                bills checked before paying,
                bank checked after paying
```

### As-is: what happens today before a payment run

> Illustrative workshop story. Contoso, its data and the times below are synthetic assumptions for discussion, not measured client figures or confirmed client process.

The system already does the per-document work: OCR reads each PO, invoice and tax invoice, and the rules (`verify_invoice`) mark each bill APPROVED, ON HOLD or REJECTED. But the decision "can we press transfer on Friday?" is still put together by hand. An AP officer exports the rule results to a spreadsheet, filters which bills are clear, and opens each held bill to understand why. They compare the bank account on suspicious invoices against the vendor master, and download the bank statement to tick off each recorded payment line by line. They search the policy PDF for the clause that explains each hold, then write a summary email to the CFO and separate emails to every supplier that must fix something. The information exists, but it is spread across four places (rule results, AP database, bank statement, policy), so the work is slow, repetitive and easy to get wrong under Friday time pressure. A changed bank account or an unmatched bank debit can slip through simply because nobody had time to cross-check it.

### Why an agent, if the system already checks invoices?

Rules answer "is this one invoice correct?". The payment run needs "across everything, what is safe to pay, what is risky, who must act, and what do we tell them?". That is a multi-step, cross-source job, which is what an agent harness is for:

- **Plans first, acts after approval.** It lists the steps as todos, and a person approves the plan before anything runs.
- **Works in parallel.** Three specialist subagents run at the same time: one reads rule results, one compares AP with the bank, one finds the policy clauses.
- **Follows a checklist.** Skills hold the team's how-to (for example `payment-run-check`), so every run follows the same steps.
- **Produces real paperwork.** It writes a 1-page CFO brief and supplier email drafts as files, with every case accounted for.
- **Stays inside controls.** Code decides outcomes and totals. The agent cannot approve, pay or write to the AP database, and every tool call is logged.

It never redoes OCR or changes a rule outcome. It removes the manual gathering, cross-checking and writing around those results.

### What it reduces (illustrative)

| Step before a payment run | As-is (manual) | With the agent |
|---|---|---|
| Collect rule results and sort bills into pay / hold | ~30 min (export, filter) | seconds (`payment_run_triage`) |
| Check for changed bank accounts (fraud signal) | ~20 min, often skipped | automatic, every bill |
| Match recorded payments to the bank statement | ~45 min (line by line) | seconds (`reconcile_payments_to_bank`) |
| Find the policy clause for each exception | ~20 min (search the PDF) | `PolicyResearcher`, in parallel |
| Write the CFO summary and supplier emails | ~45 min | drafts in ~2 to 4 min, person reviews ~10 min |
| **Total per run** | **~2 to 3 hours** | **~15 minutes, mostly human review** |

Treat these as starting assumptions to validate with the client's AP team (volume per run, how often fraud checks are skipped, who signs off). The bigger win is consistency: every run checks every bill, bank line and supplier the same way, and leaves an audit trail.

**Scenario (for non-accountants): the Friday payment run.** Before pressing "transfer", the finance team asks which bills are safe to pay, which to hold, which look like a scammer changed the bank account, and whether money the system says was paid really left the bank. The agent sorts every item into four lanes and creates two real files.

| Lane | Meaning | Synthetic data |
|---|---|---|
| 🟢 โอนได้ | APPROVED by the rules | INV-SOS-2026-0415, INV-ENG-2026-001 (THB 70,667.00) |
| 🔴 สงสัยมิจฉาชีพ | Invoice bank account differs from the vendor master | INV-CMP-2026-0057 (THB 28,676.00) |
| 🟡 พักไว้ก่อน | Other ON HOLD / REJECTED (over-billing, short delivery) | INV-TTS-2026-118, INV-BEL-7781 (THB 154,312.00) |
| 🔍 เงินไม่ตรงกับธนาคาร | Payments vs bank statement exceptions | INV-BEL-7702 (diff 448.00), INV-RPM-2026-10 (no debit, 81,600.00), BST-005 (unknown debit, 5,000.00) |

| Harness part | AP Controller use |
|---|---|
| Instructions | Thai controller role, as-of date, guardrails: rules decide outcomes; no approval, payment or AP DB write |
| Skills (`src/scripts/harness_skills/`) | `payment-run-check` (this scenario), `ap-pre-payment-review`, `ap-payment-reconciliation`, `ap-exception-aging`, `ap-close-workpaper`, plus the existing `ap-review-memo` |
| Background subagents | `InvoiceVerifier` (rules, `payment_run_triage`), `LedgerAnalyst` (reconciliation, aging, SELECT), `PolicyResearcher` (policy sections), run in parallel |
| Lead tools | `save_cfo_brief` and `save_supplier_followups` write fixed-name files. Code writes lanes, totals, next step and owner per case; the model writes only the plain-language comment and the draft messages. If a case has no draft, the tool replies `MISSING` and keeps earlier drafts, so the agent retries only the gaps |
| Todos + plan/execute | Starts in `plan`. The agent cannot switch mode itself (`expose_mode_set=False`); a person approves the plan in the console picker or types `/mode execute`. In execute it loops while todos remain (max 6) |
| Middleware | `plan_mode_guard` blocks subagent tasks and file writes in plan mode; `plan_finish_guard` removes tool access once the plan's todos exist, so a small model returns the plan instead of looping; every tool call is appended to `data/agent_workpapers/audit_log.jsonl` |
| File memory | Files in `data/agent_workpapers/<session-id>/` (gitignored). Drafts, not AP records, never sent |
| Console (`src/scripts/harness_console/`) | The terminal UI from the Agent Framework [build your own claw](https://github.com/microsoft/agent-framework/tree/main/python/samples/02-agents/harness/build_your_own_claw) samples, vendored unchanged (MIT), plus a `/files` command |

Numbers come from code in `src/scripts/ap_finance_tools.py` (`payment_run_triage`, `verify_all_sample_invoices`, `reconcile_payments_to_bank`, `open_invoice_aging`), so the model explains results instead of calculating them.

```bash
python src/scripts/13_harness_agent.py --describe   # offline: instructions, skills, subagents, tools
python src/scripts/13_harness_agent.py              # interactive console
python src/scripts/13_harness_agent.py --once       # non-interactive: plan, auto-approve, execute, print the answer
python src/scripts/ap_finance_tools.py              # offline: the numbers the subagents will report
```

In the console paste the Friday prompt (also shown by `--describe`):

`วันศุกร์นี้ (2026-11-27) เราจะกดโอนเงินให้ซัพพลายเออร์ ระบบอ่านและตรวจใบแจ้งหนี้ทุกใบไปแล้ว ก่อนกดโอนช่วยบอกหน่อยว่า บิลไหนโอนได้ บิลไหนต้องพักไว้ บิลไหนดูเหมือนมิจฉาชีพแอบเปลี่ยนเลขบัญชี และเงินที่ระบบบอกว่าจ่ายไปแล้ว ออกจากบัญชีธนาคารจริงไหม แล้วทำสรุป 1 หน้าให้ CFO กับร่างอีเมลถึงซัพพลายเออร์ที่ต้องตามเรื่อง เป็นไฟล์จริง`

In plan mode the agent answers with a plan and a picker: choose the approve option (or type `/mode execute`). Then type `/files` to see `payment-run-brief-2026-11-27.md` and `supplier-followups-2026-11-27.md`. Commands: `/todos`, `/mode [plan|execute]`, `/files`, `/session-export <file>`, `/exit`. Follow-up prompts: `มีเงินออกจากบัญชี 5,000 บาทที่ไม่รู้ที่มา น่าจะเป็นอะไร ต้องถามใคร`, `ถ้าโอนเฉพาะบิลที่ปลอดภัย ศุกร์นี้ต้องเตรียมเงินเท่าไหร่`.

Observe: which skills load, the todos, three subagents running in parallel, the `MISSING` retry on supplier drafts, the two files and `audit_log.jsonl`. The model's wording can vary (and a small model like gpt-4o-mini makes mistakes in its own comment); the code-written lanes and totals must not.

**Checkpoint:** name one control enforced by the prompt and one enforced by code, and explain why a finance harness needs the second kind.

## 5.4 Optional: view the workflows in the Lab 3 app

Do this after the scripts. If the Lab 3 app does not yet have a workflow panel, ask Copilot to add one:

```text
Extend the local Lab 3 app with a Thai Lab 5 panel at /?lab=5. Reuse
src/scripts/07_graph_workflow.py, 08_human_review.py and
09_multi_agent_handoff.py and the existing images/lab5-*-workflow.svg.
Show the diagrams, the current events and the human-review pause, revision,
continue and cancel actions. Support questions to the handoff workflow.
Keep workflow sessions in backend memory with a 15-minute expiry. Run the
backend on 127.0.0.1 only. Preserve existing
invoice behavior and keep verify_invoice as the sole outcome authority.
Use fictional data only and never update the AP database or make payments.
Add offline tests and run the Lab 3 checks.
```

Generated apps may differ from the screenshot.

### Panel: graph and human review

Start the backend on `127.0.0.1` and the frontend, then open `http://localhost:5173/?lab=5` and run:

1. Select the human-review workflow and start `INV-TTS-2026-118.pdf`; observe the rules result and memo.
2. Revise the draft, then continue. Confirm the outcome stays **ON HOLD**.

The diagram is static; the event list shows the current run. Sessions are in memory and expire after 15 minutes. The panel has no login: it is for a trusted local machine only, so keep the backend bound to `127.0.0.1` and do not expose it on a network.

![Lab 5 workflow panel](../images/lab5-workflow-panel.png)

### Panel: multi-agent handoff

In the same panel, choose the multi-agent handoff workflow and ask: `ใบแจ้งหนี้ขอเปลี่ยนบัญชีธนาคาร ต้องตรวจอะไร?` Observe the event list and specialist handoff. Routing is model-selected and may vary.

Also ask: `เปรียบเทียบยอดจ่ายสุทธิกับรายการเดินบัญชีของ INV-BEL-7702`. Routing can vary; if the request reaches DataAgent, compare its answer with the SQL and rows shown in Lab 2 and the Lab 3 example: the fictional payment is THB 43,248 and the statement debit is THB 42,800. A person must review the THB 448 difference. The event list does not show the agent's SQL, so inspect an actual trace if you need evidence of tool use.

![Lab 3 four-source example used for the post-payment question](../images/lab3-four-source-review.png)

**Optional after the workshop:** integrate the prepared memo agent into the reviewer app. Keep the existing rules result separate from the AI memo, and run the Lab 3 checks.
