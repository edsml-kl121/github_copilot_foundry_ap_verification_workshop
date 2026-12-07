import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { labels as t } from "./labels";
import "./style.css";

type Line = {
  line_no: number; item_code: string; description: string;
  quantity: number; unit_price: number; amount: number;
};
type Invoice = {
  invoice_number: string; invoice_date: string; due_date: string; po_number: string;
  vendor_name: string; vendor_tax_id: string; buyer_tax_id: string;
  bank_name: string; bank_account: string; currency: string;
  subtotal: number; vat: number; total: number; lines: Line[];
};
type Source = {
  kind: "sample_json" | "request" | "database" | "rule" | "calculated";
  filename?: string | null; path?: string; column?: string;
  row_key?: Record<string, string | number> | null; query_index?: number;
  query_indexes?: number[]; aggregation?: string;
};
type Evidence = {
  field: string; value: string | number | null; unit: string | null;
  amount_type?: string | null; record_id?: string | null; source: Source;
};
type Calculation = Evidence & { formula: string; threshold?: string | number | null; inputs: Evidence[] };
type Comparison = { sides: [Evidence, Evidence]; calculations: Calculation[]; item_code?: string | null };
type Check = {
  id: string; section: string; status: string; detail: string;
  policy: { check_id: string; section: string; document: string; page: number | null };
  comparisons: Comparison[];
};
type DatabaseQuery = { sql: string; parameters: (string | number | null)[]; row_count: number;
  columns: string[]; rows: Record<string, unknown>[] };
type Result = {
  outcome: keyof typeof t.outcomes;
  approver: string;
  withholding_tax: { rate_pct: number; amount: number; net_payable: number } | null;
  checks: Check[];
  database_queries: DatabaseQuery[];
  net_payable_calculation: Calculation | null;
};
type ReviewStatus = keyof typeof t.reviewStatuses;
type QueueItem = {
  id: number; invoice: Invoice; verification: Result;
  review_status: ReviewStatus; notes: string; created_at: string; updated_at: string;
};
type QueueList = { database: string; items: QueueItem[] };
type QueueResponse = { database: string; item: QueueItem };

type Provenance = Record<string, { page: number | null; text: string | null; position: string[] | null }>;
type DocumentView = { name: string; url: string; image: boolean; sample: boolean };

type FourRecord = Record<string, string | number | null>;
type FourDocument = { data: FourRecord; source: { filename: string; path: string; ocr: boolean } };
type FourSource = {
  pre_payment: {
    po: { data: FourRecord; lines: FourRecord[]; pre_vat_total: number; query_indexes: number[]; formula: string };
    invoice: FourDocument; tax_invoice: FourDocument;
  };
  post_payment: { payment: FourRecord; bank_statement: FourRecord;
    difference: { value: number; currency: string; formula: string }; query_index: number };
  database_queries: DatabaseQuery[];
};


async function request<T>(url: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error(t.error);
  }
  if (!response.ok) {
    let message: string = t.error;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
        message = body.detail;
      }
    } catch { /* Network and non-JSON responses use the Thai fallback. */ }
    throw new Error(message);
  }
  try {
    return await response.json() as T;
  } catch {
    throw new Error(t.error);
  }
}

async function requestDocument(url: string): Promise<Blob> {
  let response: Response;
  try { response = await fetch(url); } catch { throw new Error(t.error); }
  if (!response.ok) {
    let message: string = t.error;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") message = body.detail;
    } catch { /* Use the Thai fallback. */ }
    throw new Error(message);
  }
  return response.blob();
}

function display(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return t.unavailable;
  return typeof value === "number" ? value.toLocaleString("th-TH", { maximumFractionDigits: 2 }) : value;
}

function evidenceValue(item: Evidence) {
  if (typeof item.value === "number" && item.unit && item.unit !== "%" && item.unit !== "หน่วย") {
    return item.value.toLocaleString("th-TH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  if (item.field === "variance_pct" && typeof item.value === "number" && item.value > 0) return `+${display(item.value)}`;
  return display(item.value);
}

function FourSourceComparison() {
  const [data, setData] = useState<FourSource | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    setLoading(true); setError("");
    try { setData(await request<FourSource>("/api/four-source/INV-BEL-7702")); }
    catch (e) { setError(e instanceof Error ? e.message : t.error); }
    finally { setLoading(false); }
  }

  function amount(value: string | number | null | undefined) {
    return typeof value === "number" ? `${value.toLocaleString("th-TH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} THB` : display(value);
  }
  function field(label: string, value: string | number | null | undefined, source: string, monetary = false) {
    return <div key={label}><dt>{label}</dt><dd>{monetary ? amount(value) : display(value)}
      <br /><small>{t.source}: {source}</small></dd></div>;
  }
  function documentView(title: string, doc: FourDocument) {
    const source = (key: string) => `${doc.source.filename} · ${doc.source.path}.${key}`;
    return <article className="evidence-value"><h4>{title}</h4>
      <p>{t.noOcr}</p>
      <dl>
        {field(t.invoiceNumber, doc.data.invoice_number, source("invoice_number"))}
        {title === t.fourTaxInvoice && field(t.fourTaxNumber, doc.data.tax_invoice_number, source("tax_invoice_number"))}
        {field(t.poNumber, doc.data.po_number, source("po_number"))}
        {field(t.fourDocumentDate, doc.data.document_date, source("document_date"))}
        {field(t.fourBuyerName, doc.data.buyer_name, source("buyer_name"))}
        {field(t.buyerTaxId, doc.data.buyer_tax_id, source("buyer_tax_id"))}
        {field(t.vendorName, doc.data.vendor_name, source("vendor_name"))}
        {field(t.vendorTaxId, doc.data.vendor_tax_id, source("vendor_tax_id"))}
        {field(t.subtotal, doc.data.subtotal, source("subtotal"), true)}
        {field(t.vat, doc.data.vat, source("vat"), true)}
        {field(t.fourGross, doc.data.total, source("total"), true)}
        {field(t.currency, doc.data.currency, source("currency"))}
      </dl>
    </article>;
  }

  return <section>
    <h2>{t.fourTitle}</h2><p>{t.fourNotice}</p><p>{t.fourNeutral}</p>
    <button type="button" disabled={loading} onClick={() => void load()}>{t.fourLoad}</button>
    {loading && <p role="status">{t.fourLoading}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {data && <>
      <h3>{t.fourPre}</h3>
      <div className="evidence-grid">
        <article className="evidence-value"><h4>{t.fourPo}</h4>
          <dl>
            {field(t.poNumber, data.pre_payment.po.data.po_number, "purchase_orders.po_number · SQL #1")}
            {field(t.fourPoDate, data.pre_payment.po.data.po_date, "purchase_orders.po_date · SQL #1")}
            {field(t.fourBuyerName, data.pre_payment.po.data.buyer_name, t.unavailable)}
            {field(t.buyerTaxId, data.pre_payment.po.data.buyer_tax_id, t.unavailable)}
            {field(t.vendorName, data.pre_payment.po.data.vendor_name, "vendors.vendor_name · SQL #1")}
            {field(t.vendorTaxId, data.pre_payment.po.data.vendor_tax_id, "vendors.tax_id · SQL #1")}
            {field(t.fourPreVatTotal, data.pre_payment.po.pre_vat_total, `${data.pre_payment.po.formula} · SQL #2`, true)}
            {field(t.vat, null, t.unavailable)}
            {field(t.fourGross, null, t.unavailable)}
            {field(t.currency, data.pre_payment.po.data.currency, "purchase_orders.currency · SQL #1")}
          </dl>
          <details><summary>{t.fourPoLines}</summary><pre>{JSON.stringify(data.pre_payment.po.lines, null, 2)}</pre></details>
        </article>
        {documentView(t.fourInvoice, data.pre_payment.invoice)}
        {documentView(t.fourTaxInvoice, data.pre_payment.tax_invoice)}
      </div>
      <h3>{t.fourPost}</h3>
      <div className="evidence-grid">
        <article className="evidence-value"><h4>{t.fourPayment}</h4><dl>
          {field(t.fourPaymentId, data.post_payment.payment.payment_id, "payments.payment_id · SQL #3")}
          {field(t.fourInvoiceId, data.post_payment.payment.invoice_id, "invoices.invoice_id · SQL #3")}
          {field(t.invoiceNumber, data.post_payment.payment.invoice_number, "invoices.invoice_number · SQL #3")}
          {field(t.invoiceDate, data.post_payment.payment.invoice_date, "invoices.invoice_date · SQL #3")}
          {field(t.dueDate, data.post_payment.payment.due_date, "invoices.due_date · SQL #3")}
          {field(t.fourPaymentDate, data.post_payment.payment.payment_date, "payments.payment_date · SQL #3")}
          {field(t.fourGross, data.post_payment.payment.gross_amount, "payments.gross_amount · SQL #3", true)}
          {field(t.whtAmount, data.post_payment.payment.wht_amount, "payments.wht_amount · SQL #3", true)}
          {field(t.netPayable, data.post_payment.payment.net_paid, "payments.net_paid · SQL #3", true)}
        </dl></article>
        <article className="evidence-value"><h4>{t.fourBank}</h4><dl>
          {field(t.fourStatementId, data.post_payment.bank_statement.statement_entry_id, "bank_statement_entries.statement_entry_id · SQL #3")}
          {field(t.fourReference, data.post_payment.bank_statement.payment_reference, "bank_statement_entries.payment_reference · SQL #3")}
          {field(t.fourTransactionDate, data.post_payment.bank_statement.transaction_date, "bank_statement_entries.transaction_date · SQL #3")}
          {field(t.fourDebit, data.post_payment.bank_statement.debit_amount, "bank_statement_entries.debit_amount · SQL #3", true)}
        </dl></article>
      </div>
      <p><strong>{t.fourDifference}: {amount(data.post_payment.difference.value)}</strong><br />
        {t.formula}: {data.post_payment.difference.formula} · SQL #{data.post_payment.query_index + 1}</p>
      <details><summary>{t.fourQueries}</summary><p>{t.dbSource}</p>
        {data.database_queries.map((query, index) => <article className="query" key={index}>
          <h4>SQL #{index + 1}</h4><pre>{query.sql}</pre>
          <p>{t.parameters}: <code>{JSON.stringify(query.parameters)}</code></p>
          <p>{t.rowCount}: {query.row_count} · {t.columns}: {query.columns.join(", ")}</p>
          <pre>{JSON.stringify(query.rows, null, 2)}</pre>
        </article>)}
      </details>
    </>}
  </section>;
}

function ReviewQueue({ refresh, onSelect }: { refresh: number; onSelect: (item: QueueItem) => void }) {
  const [items, setItems] = useState<QueueItem[]>([]);
  const [active, setActive] = useState<QueueItem | null>(null);
  const [reviewStatus, setReviewStatus] = useState<ReviewStatus>("PENDING");
  const [notes, setNotes] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [listLoaded, setListLoaded] = useState(false);

  async function loadQueue() {
    setLoading(t.queueLoading);
    setError("");
    try {
      setItems((await request<QueueList>("/api/review-queue")).items);
      setListLoaded(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }
  useEffect(() => { void loadQueue(); }, [refresh]);

  async function selectItem(id: number) {
    setLoading(t.queueLoading); setError(""); setMessage("");
    try {
      const item = (await request<QueueResponse>(`/api/review-queue/${id}`)).item;
      setActive(item); onSelect(item); setReviewStatus(item.review_status); setNotes(item.notes);
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  async function updateItem() {
    if (!active) return;
    setLoading(t.queueUpdating); setError(""); setMessage("");
    try {
      const item = (await request<QueueResponse>(`/api/review-queue/${active.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ review_status: reviewStatus, notes }),
      })).item;
      setActive(item);
      setItems((current) => current.map((existing) => existing.id === item.id ? item : existing));
      setMessage(t.queueUpdated);
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  const outstanding = items.filter((item) => item.review_status !== "DONE");
  const issues = outstanding.reduce((sum, item) => sum + item.verification.checks.filter((check) => check.status !== "PASS").length, 0);
  const filtered = items.filter((item) =>
    (!outcomeFilter || item.verification.outcome === outcomeFilter) &&
    (!statusFilter || item.review_status === statusFilter));
  const pendingChecks = active?.verification.checks.filter((check) => check.status !== "PASS") ?? [];

  return <section>
    <h2>{t.queueTitle}</h2><p>{t.queueDatabase}</p>
    <button type="button" disabled={!!loading} onClick={() => void loadQueue()}>{t.queueRefresh}</button>
    {loading && <p role="status">{loading}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {message && <p role="status">{message}</p>}
    {listLoaded && <>
      <dl>
        <div><dt>{t.queueTotal}</dt><dd>{items.length}</dd></div>
        <div><dt>{t.queueAttention}</dt><dd>{outstanding.length}</dd></div>
        <div><dt>{t.queueIssues}</dt><dd>{issues}</dd></div>
      </dl>
      <h3>{t.queueOutcomeCounts}</h3>
      <ul>{Object.entries(t.outcomes).map(([outcome, label]) =>
        <li key={outcome}>{label} ({outcome}): {items.filter((item) => item.verification.outcome === outcome).length}</li>)}</ul>
      <h3>{t.queueStatusCounts}</h3>
      <ul>{Object.entries(t.reviewStatuses).map(([status, label]) =>
        <li key={status}>{label}: {items.filter((item) => item.review_status === status).length}</li>)}</ul>
      <label htmlFor="queue-outcome">{t.queueFilterOutcome}</label>
      <select id="queue-outcome" value={outcomeFilter} onChange={(event) => setOutcomeFilter(event.target.value)}>
        <option value="">{t.queueAll}</option>
        {Object.entries(t.outcomes).map(([value, label]) => <option key={value} value={value}>{label} ({value})</option>)}
      </select>
      <label htmlFor="queue-status">{t.queueFilterStatus}</label>
      <select id="queue-status" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
        <option value="">{t.queueAll}</option>
        {Object.entries(t.reviewStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      {filtered.length === 0 ? <p>{t.queueEmpty}</p> : <div className="table-wrap"><table>
        <thead><tr>{[t.invoiceNumber, t.vendorName, t.outcome, t.reviewStatus, t.queueIssues, t.queueDetails].map((label) => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{filtered.map((item) => <tr key={item.id}>
          <td>{display(item.invoice.invoice_number)}</td><td>{display(item.invoice.vendor_name)}</td>
          <td>{t.outcomes[item.verification.outcome]} ({item.verification.outcome})</td>
          <td>{t.reviewStatuses[item.review_status]}</td>
          <td>{item.verification.checks.filter((check) => check.status !== "PASS").length}</td>
          <td><button type="button" disabled={!!loading} onClick={() => void selectItem(item.id)}>{t.queueView}</button></td>
        </tr>)}</tbody>
      </table></div>}
    </>}
    {active && <div>
      <h3>{t.queueDetails}: {active.invoice.invoice_number}</h3>
      <dl>{([
        [t.invoiceDate, active.invoice.invoice_date], [t.dueDate, active.invoice.due_date],
        [t.poNumber, active.invoice.po_number], [t.vendorName, active.invoice.vendor_name],
        [t.vendorTaxId, active.invoice.vendor_tax_id], [t.buyerTaxId, active.invoice.buyer_tax_id],
        [t.bankName, active.invoice.bank_name], [t.bankAccount, active.invoice.bank_account],
        [t.currency, active.invoice.currency], [t.subtotal, active.invoice.subtotal],
        [t.vat, active.invoice.vat], [t.total, active.invoice.total],
      ] as [string, string | number | null | undefined][]).map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{display(value)}</dd></div>)}</dl>
      <h3>{t.lines}</h3>
      <div className="table-wrap"><table>
        <thead><tr>{[t.lineNo, t.itemCode, t.description, t.quantity, t.unitPrice, t.amount].map((label) => <th key={label}>{label}</th>)}</tr></thead>
        <tbody>{active.invoice.lines.map((line, index) => <tr key={`${line.line_no}-${index}`}>
          {[line.line_no, line.item_code, line.description, line.quantity, line.unit_price, line.amount].map((value, i) => <td key={i}>{display(value)}</td>)}
        </tr>)}</tbody>
      </table></div>
      <p>{t.outcome}: {t.outcomes[active.verification.outcome]} ({active.verification.outcome})</p>
      <h3>{t.queueIssues}</h3>
      {pendingChecks.length ? <ul className="checks">{pendingChecks.map((check, index) => <li key={`${check.id}-${index}`}>
        <strong>{check.id} · {t.section} {check.section} · {t.status[check.status as keyof typeof t.status] ?? check.status}</strong>
        <p>{t.checkDescriptions[check.id]?.[check.status] ?? t.unknownCheck}</p>
        <details><summary>{t.original}</summary><p>{check.detail}</p></details>
      </li>)}</ul> : <p>{t.queueNoIssues}</p>}
      <label htmlFor="review-status">{t.reviewStatus}</label>
      <select id="review-status" disabled={!!loading} value={reviewStatus} onChange={(event) => setReviewStatus(event.target.value as ReviewStatus)}>
        {Object.entries(t.reviewStatuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <label htmlFor="review-notes">{t.queueNotes}</label>
      <textarea id="review-notes" disabled={!!loading} maxLength={4000} value={notes} onChange={(event) => setNotes(event.target.value)} />
      <button type="button" disabled={!!loading} onClick={() => void updateItem()}>{t.queueUpdate}</button>
    </div>}
  </section>;
}

type ChatMessage = { role: "user" | "assistant"; content: string };

function Chat({ invoice, queueItem }: { invoice: Invoice | null; queueItem: QueueItem | null }) {
  const [context, setContext] = useState("none");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const selectedContext = context === "invoice" && invoice ? "invoice" :
    context === "queue" && queueItem ? "queue" : "none";

  async function send() {
    const text = question.trim();
    if (!text || loading) return;
    setLoading(true); setError("");
    try {
      const body = {
        question: text,
        history: messages.slice(-10).map((message) => ({ ...message, content: message.content.slice(0, 4000) })),
        ...(selectedContext === "invoice" ? { invoice } : {}),
        ...(selectedContext === "queue" ? { review_item_id: queueItem?.id } : {}),
      };
      const response = await request<{ route: string; answer: string }>("/api/chat", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      setMessages((current) => [...current, { role: "user", content: text }, { role: "assistant", content: response.answer }]);
      setQuestion("");
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(false); }
  }

  return <section>
    <h2>{t.chatTitle}</h2><p>{t.chatNotice}</p>
    <label htmlFor="chat-context">{t.chatContext}</label>
    <select id="chat-context" value={selectedContext} disabled={loading} onChange={(event) => setContext(event.target.value)}>
      <option value="none">{t.chatNoContext}</option>
      {invoice && <option value="invoice">{t.chatCurrent}: {invoice.invoice_number}</option>}
      {queueItem && <option value="queue">{t.chatQueueItem}: #{queueItem.id} {queueItem.invoice.invoice_number}</option>}
    </select>
    <div aria-live="polite">{messages.map((message, index) => <div className="chat-message" key={index}>
      <strong>{message.role === "user" ? t.chatUser : t.chatAssistant}</strong>
      <p>{message.content}</p>
    </div>)}</div>
    <form onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <label htmlFor="chat-question">{t.chatQuestion}</label>
      <textarea id="chat-question" maxLength={4000} value={question} disabled={loading}
        onChange={(event) => setQuestion(event.target.value)} />
      <button type="submit" disabled={loading || !question.trim()}>{t.chatSend}</button>
    </form>
    {loading && <p role="status">{t.chatLoading}</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}

function App() {
  const [samples, setSamples] = useState<string[]>([]);
  const [selected, setSelected] = useState("");
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [loading, setLoading] = useState("");
  const [error, setError] = useState("");
  const [listFailed, setListFailed] = useState(false);
  const [queriesOpen, setQueriesOpen] = useState(false);
  const [original, setOriginal] = useState<Invoice | null>(null);
  const [provenance, setProvenance] = useState<Provenance>({});
  const [documentView, setDocumentView] = useState<DocumentView | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [viewerPage, setViewerPage] = useState<number | null>(null);
  const [stale, setStale] = useState(false);
  const [lineStructureChanged, setLineStructureChanged] = useState(false);
  const [chatQueueItem, setChatQueueItem] = useState<QueueItem | null>(null);

  useEffect(() => () => {
    if (documentView?.url.startsWith("blob:")) URL.revokeObjectURL(documentView.url);
  }, [documentView]);

  function valueAt(item: Invoice | null, path: string): unknown {
    if (!item) return null;
    const line = /^lines\[(\d+)\]\.(\w+)$/.exec(path);
    if (line) return item.lines[Number(line[1])]?.[line[2] as keyof Line] ?? null;
    return item[path as keyof Invoice] ?? null;
  }

  function originView(path: string, previous = false) {
    const source = provenance[path];
    if (!previous && path.startsWith("lines[") && lineStructureChanged) return <small>{t.sourceEdited} · {t.changedLines}</small>;
    const edited = !previous && valueAt(invoice, path) !== valueAt(original, path);
    const initial = documentView && !documentView.sample ? t.sourceDocument : t.sampleSource;
    return <small>
      {edited && <>{t.sourceEdited} · {t.originalValue}: {display(valueAt(original, path) as string | number | null)} · </>}
      {initial}{documentView && <> · {documentView.name}</>}
      {documentView?.sample && <> · ground_truth.json · $[{JSON.stringify(`${selected}.pdf`)}].{path} · {t.noOcr}</>}
      {documentView && !documentView.sample && <>
        {" · "}{documentView.image ? t.image : source?.page ? `${t.page} ${source.page}` : t.noPage}
        {source?.text && <> · {t.candidate}: {source.text}</>}
        {source?.position && <> · {t.position}: {source.position.join(", ")}</>}
        {source?.page && !documentView.image && <button className="link-button" type="button" onClick={() => {
          setViewerPage(source.page); document.getElementById("document-viewer")?.scrollIntoView();
        }}>{t.openPage}</button>}
      </>}
    </small>;
  }

  function jumpQuery(index: number) {
    setQueriesOpen(true);
    window.setTimeout(() => document.getElementById(`query-${index}`)?.scrollIntoView(), 0);
  }

  function sourceView(source: Source) {
    if ((source.kind === "sample_json" || source.kind === "request") && source.path && original) {
      const path = source.path.replace(/^\$\.invoice\./, "").replace(/^\$\[.*?\]\./, "");
      return originView(path);
    }
    if (source.kind === "sample_json") return <>{t.sampleSource}: data/invoices/{source.filename} · {source.path}<br />{t.noOcr}</>;
    if (source.kind === "request") return <>{t.requestSource}: {source.path}<br />{t.noOcr}</>;
    if (source.kind === "rule") return <>{t.ruleSource}</>;
    if (source.kind === "calculated") return <>{t.calculated}</>;
    const indexes = source.query_indexes ?? (source.query_index === undefined ? [] : [source.query_index]);
    return <>{t.dbSource}<br />{source.column} · {source.aggregation && <>{source.aggregation} ({t.groupSource}) · </>}
      {source.row_key && JSON.stringify(source.row_key)}{" "}
      {source.column?.startsWith("invoices.") && <>{t.historySource} · </>}
      {indexes.map(index => <button className="link-button" type="button" key={index} onClick={() => jumpQuery(index)}>
        {t.jumpQuery} #{index + 1}
      </button>)}
    </>;
  }

  function evidenceView(item: Evidence, id?: string) {
    return <div className="evidence-value" id={id}>
      <strong>{t.field}: {item.field}</strong>
      <div>{t.value}: {evidenceValue(item)} {item.unit ?? ""}</div>
      <div>{t.unit}: {item.unit ?? t.unavailable} · {t.amountType}: {
        item.amount_type ? (t[item.amount_type as "pre_vat" | "incl_vat" | "net"] ?? item.amount_type) : t.unavailable
      }</div>
      <div>{t.record}: {item.record_id ?? t.unavailable}</div>
      <div>{t.source}: {sourceView(item.source)}</div>
    </div>;
  }

  function calculationView(item: Calculation, index: number) {
    return <div className="calculation" key={`${item.field}-${index}`}>
      <strong>{t.calculated}: {item.field} = {evidenceValue(item)} {item.unit ?? ""}</strong>
      <div>{t.formula}: {item.formula}</div>
      {item.threshold != null && <div>{t.threshold}: {item.threshold}{typeof item.threshold === "number" ? "%" : ""}</div>}
      <div>{t.inputs}:</div>
      {item.inputs.map((input, i) => <div key={i}>
        {evidenceView(input)}
        {"inputs" in input && calculationView(input as Calculation, i)}
      </div>)}
    </div>;
  }
  const [queueRefresh, setQueueRefresh] = useState(0);
  const [saved, setSaved] = useState(false);

  async function loadList() {
    setLoading(t.loading);
    setError("");
    try {
      setSamples(await request<string[]>("/api/samples"));
      setListFailed(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
      setListFailed(true);
    } finally { setLoading(""); }
  }

  useEffect(() => { void loadList(); }, []);

  async function loadSample(number: string) {
    setSelected(number);
    setInvoice(null);
    setResult(null);
    setOriginal(null); setProvenance({}); setDocumentView(null); setViewerPage(null);
    setStale(false); setLineStructureChanged(false);
    setSaved(false);
    setError("");
    if (!number) return;
    setLoading(t.loading);
    try {
      const loaded = await request<Invoice>(`/api/samples/${encodeURIComponent(number)}`);
      const pdf = await requestDocument(`/api/samples/${encodeURIComponent(number)}/document`);
      setInvoice(loaded); setOriginal(structuredClone(loaded));
      setDocumentView({ name: `${number}.pdf`, url: URL.createObjectURL(pdf), image: false, sample: true });
    } catch (e) {
      setSelected("");
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  async function upload() {
    if (!file) return;
    setError(""); setLoading(t.extracting); setInvoice(null); setOriginal(null); setResult(null);
    setSaved(false); setSelected(""); setDocumentView(null); setProvenance({});
    setStale(false); setLineStructureChanged(false); setViewerPage(null);
    try {
      const form = new FormData(); form.append("file", file);
      const response = await request<{ invoice: Invoice; provenance: Provenance }>("/api/documents/extract", { method: "POST", body: form });
      setInvoice(response.invoice); setOriginal(structuredClone(response.invoice)); setProvenance(response.provenance);
      setDocumentView({ name: file.name, url: URL.createObjectURL(file), image: !file.name.toLowerCase().endsWith(".pdf"), sample: false });
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  function updateField(key: keyof Invoice, value: string, numeric: boolean) {
    setInvoice(current => current ? { ...current, [key]: numeric ? (value === "" ? null : Number(value)) : (value || null) } : current);
    if (result) setStale(true);
    setSaved(false);
  }

  function updateLine(index: number, key: keyof Line, value: string, numeric: boolean) {
    setInvoice(current => current ? { ...current, lines: current.lines.map((line, i) =>
      i === index ? { ...line, [key]: numeric ? (value === "" ? null : Number(value)) : (value || null) } : line) } : current);
    if (result) setStale(true);
    setSaved(false);
  }

  async function verify() {
    if (!invoice) return;
    setResult(null);
    setSaved(false);
    setError("");
    setLoading(t.verifyLoading);
    try {
      setResult(await request<Result>("/api/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ invoice }),
      }));
      setStale(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  async function saveToQueue() {
    if (!invoice || !result || stale) return;
    setError(""); setSaved(false); setLoading(t.queueSaving);
    try {
      await request<QueueResponse>("/api/review-queue", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ invoice }),
      });
      setSaved(true); setQueueRefresh((current) => current + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  const fields: [keyof Invoice, string, boolean][] = [
    ["invoice_number", t.invoiceNumber, false], ["invoice_date", t.invoiceDate, false],
    ["due_date", t.dueDate, false], ["po_number", t.poNumber, false],
    ["vendor_name", t.vendorName, false], ["vendor_tax_id", t.vendorTaxId, false],
    ["buyer_tax_id", t.buyerTaxId, false], ["bank_name", t.bankName, false],
    ["bank_account", t.bankAccount, false], ["currency", t.currency, false],
    ["subtotal", t.subtotal, true], ["vat", t.vat, true], ["total", t.total, true],
  ];
  const lineFields: [keyof Line, string, boolean][] = [
    ["line_no", t.lineNo, true], ["item_code", t.itemCode, false], ["description", t.description, false],
    ["quantity", t.quantity, true], ["unit_price", t.unitPrice, true], ["amount", t.amount, true],
  ];

  return <main>
    <header><h1>{t.title}</h1><p>{t.subtitle}</p><p>{t.context}</p></header>
    <section className="notice"><strong>{t.fixture}</strong></section>
    <div className="phases">
      <section><h2>{t.beforeTitle}</h2><p>{t.before}</p></section>
      <section><h2>{t.afterTitle}</h2><p>{t.after}</p></section>
    </div>
    <FourSourceComparison />
    <ReviewQueue refresh={queueRefresh} onSelect={setChatQueueItem} />
    <Chat invoice={result && !stale ? invoice : null} queueItem={chatQueueItem} />
    <section>
      <h2>{t.uploadTitle}</h2>
      <label htmlFor="document-file">{t.uploadLabel}</label>
      <input id="document-file" type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
        disabled={!!loading} onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
      <button type="button" disabled={!!loading || !file} onClick={() => void upload()}>{t.extract}</button>
      <h2>{t.sampleTitle}</h2>
      <label htmlFor="sample">{t.select}</label>
      <select id="sample" value={selected} disabled={!!loading || listFailed} onChange={(event) => void loadSample(event.target.value)}>
        <option value="">{t.placeholder}</option>
        {samples.map((sample) => <option key={sample} value={sample}>{sample}</option>)}
      </select>
      {listFailed && <button type="button" disabled={!!loading} onClick={() => void loadList()}>{t.retry}</button>}
      {loading && <p role="status">{loading}</p>}
      {error && <p role="alert" className="error">{error}</p>}
      {invoice && <>
        {documentView && <div id="document-viewer">
          <h3>{t.viewer}: {documentView.name}</h3>
          <p>{documentView.sample ? t.sampleViewer : t.extractedNotice}</p>
          {documentView.image ? <img className="document-image" src={documentView.url} alt={t.viewer} /> :
            <iframe title={t.viewer} className="document-frame" src={`${documentView.url}${viewerPage ? `#page=${viewerPage}` : ""}`} />}
        </div>}
        <h3>{documentView?.sample ? t.fields : t.extractedFields}</h3>
        <p>{t.editFields}</p>
        <div className="edit-grid">{fields.map(([key, label, numeric]) => <div key={key}>
          <label htmlFor={`field-${key}`}>{label}</label>
          <input id={`field-${key}`} type={numeric ? "number" : "text"} step={numeric ? "any" : undefined}
            disabled={!!loading} value={String(invoice[key] ?? "")}
            onChange={(event) => updateField(key, event.target.value, numeric)} />
          <div>{originView(key)}</div>
        </div>)}</div>
        <h3>{t.lines}</h3>
        {lineStructureChanged && <details><summary>{t.changedLines} · {t.originalValue}</summary>
          {original?.lines.map((line, index) => <div key={index}>
            <strong>{t.lines} {index + 1}</strong>
            {lineFields.map(([key, label]) => <div key={key}>
              {label}: {display(line[key])} · {originView(`lines[${index}].${key}`, true)}
            </div>)}
          </div>)}
        </details>}
        {invoice.lines.map((line, index) => <fieldset key={index}>
          <legend>{t.lines} {index + 1}</legend>
          <div className="edit-grid">{lineFields.map(([key, label, numeric]) => <div key={key}>
            <label htmlFor={`line-${index}-${key}`}>{label}</label>
            <input id={`line-${index}-${key}`} type={numeric ? "number" : "text"} step={numeric ? "any" : undefined}
              disabled={!!loading} value={String(line[key] ?? "")}
              onChange={(event) => updateLine(index, key, event.target.value, numeric)} />
            <div>{originView(`lines[${index}].${key}`)}</div>
          </div>)}</div>
          <button type="button" disabled={!!loading} onClick={() => {
            setInvoice({ ...invoice, lines: invoice.lines.filter((_, i) => i !== index) });
            setLineStructureChanged(true); if (result) setStale(true); setSaved(false);
          }}>{t.removeLine}</button>
        </fieldset>)}
        <button type="button" disabled={!!loading} onClick={() => {
          setInvoice({ ...invoice, lines: [...invoice.lines, { line_no: invoice.lines.length + 1, item_code: "", description: "", quantity: 0, unit_price: 0, amount: 0 }] });
          setLineStructureChanged(true); if (result) setStale(true); setSaved(false);
        }}>{t.addLine}</button>
        <button type="button" disabled={!!loading} onClick={() => void verify()}>{t.verify}</button>
        {stale && <p role="status">{t.stale}</p>}
      </>}
    </section>
    {result && !stale && <section>
      <h2>{t.result}</h2>
      <p><strong>{t.outcome}: {result.outcome}</strong> — {t.outcomes[result.outcome]}</p>
      <button type="button" disabled={!!loading || saved} onClick={() => void saveToQueue()}>{t.queueSave}</button>
      {saved && <p role="status">{t.queueSaved}</p>}
      <p><strong>{t.approver}:</strong> {t.approvers[result.approver.split(" (")[0]]} ({result.approver})</p>
      <h3>{t.wht}</h3>
      {result.withholding_tax ? <dl>
        <div><dt>{t.rate}</dt><dd>{display(result.withholding_tax.rate_pct)}%</dd></div>
        <div><dt>{t.whtAmount}</dt><dd>{display(result.withholding_tax.amount)} {invoice?.currency}</dd></div>
        <div><dt>{t.netPayable}</dt><dd>{display(result.withholding_tax.net_payable)} {invoice?.currency}</dd></div>
      </dl> : <p>{t.unavailable}</p>}
      {result.net_payable_calculation && <details><summary>{t.netCalculation}</summary>
        {calculationView(result.net_payable_calculation, 0)}</details>}
      <h3>{t.checks}</h3>
      <ul className="checks">{result.checks.map((check, index) => <li key={`${check.id}-${index}`}>
        <strong>{check.id} · {t.section} {check.section} · {t.status[check.status as keyof typeof t.status] ?? check.status}</strong>
        <p>{t.checkDescriptions[check.id]?.[check.status] ?? t.unknownCheck}</p>
        <p>{t.policy}: {check.policy.check_id} · {t.section} {check.policy.section} · {check.policy.document}<br />
          {t.noPolicyPage} · {t.ruleSource}</p>
        <h4>{t.evidence}</h4>
        {check.comparisons.map((comparison, comparisonIndex) => <div key={comparisonIndex}>
          {comparison.item_code && <strong>{t.itemCode}: {comparison.item_code}</strong>}
          <div className="evidence-grid">{comparison.sides.map((side, sideIndex) => {
            const id = `evidence-${index}-${comparisonIndex}-${sideIndex}`;
            return <div key={sideIndex}>
              <strong>{sideIndex === 0 ? t.sideInvoice : t.sideReference}</strong>{" "}
              <a href={`#${id}`}>{t.jumpEvidence}</a>
              {evidenceView(side, id)}
            </div>;
          })}</div>
          {comparison.calculations.map(calculationView)}
        </div>)}
        <details><summary>{t.original}</summary><p>{check.detail}</p></details>
      </li>)}</ul>
      <details open={queriesOpen} onToggle={(event) => setQueriesOpen(event.currentTarget.open)}>
        <summary>{t.queries}</summary>
        <p>{t.dbSource} · {t.readOnly}</p>
        {result.database_queries.map((query, index) => <article className="query" id={`query-${index}`} key={index}>
          <h4>#{index + 1}</h4>
          <pre>{query.sql}</pre>
          <p>{t.parameters}: <code>{JSON.stringify(query.parameters)}</code></p>
          <p>{t.rowCount}: {query.row_count} · {t.columns}: {query.columns.join(", ")}</p>
          {query.row_count ? <><strong>{t.rows}</strong><pre>{JSON.stringify(query.rows, null, 2)}</pre></> : <p>{t.noRows}</p>}
        </article>)}
      </details>
    </section>}
  </main>;
}

createRoot(document.getElementById("root")!).render(<App />);
