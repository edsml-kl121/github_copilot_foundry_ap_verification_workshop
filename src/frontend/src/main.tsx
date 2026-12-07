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
type Check = { id: string; section: string; status: string; detail: string };
type Result = {
  outcome: keyof typeof t.outcomes;
  approver: string;
  withholding_tax: { rate_pct: number; amount: number; net_payable: number } | null;
  checks: Check[];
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

function display(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return t.unavailable;
  return typeof value === "number" ? value.toLocaleString("th-TH", { maximumFractionDigits: 2 }) : value;
}

function App() {
  const [samples, setSamples] = useState<string[]>([]);
  const [selected, setSelected] = useState("");
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [loading, setLoading] = useState("");
  const [error, setError] = useState("");
  const [listFailed, setListFailed] = useState(false);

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
    setError("");
    if (!number) return;
    setLoading(t.loading);
    try {
      setInvoice(await request<Invoice>(`/api/samples/${encodeURIComponent(number)}`));
    } catch (e) {
      setSelected("");
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  async function verify() {
    if (!invoice) return;
    setResult(null);
    setError("");
    setLoading(t.verifyLoading);
    try {
      setResult(await request<Result>("/api/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ invoice }),
      }));
    } catch (e) {
      setError(e instanceof Error ? e.message : t.error);
    } finally { setLoading(""); }
  }

  const fields: [string, string | number | null | undefined][] = invoice ? [
    [t.invoiceNumber, invoice.invoice_number], [t.invoiceDate, invoice.invoice_date],
    [t.dueDate, invoice.due_date], [t.poNumber, invoice.po_number],
    [t.vendorName, invoice.vendor_name], [t.vendorTaxId, invoice.vendor_tax_id],
    [t.buyerTaxId, invoice.buyer_tax_id], [t.bankName, invoice.bank_name],
    [t.bankAccount, invoice.bank_account], [t.currency, invoice.currency],
    [t.subtotal, invoice.subtotal], [t.vat, invoice.vat], [t.total, invoice.total],
  ] : [];

  return <main>
    <header><h1>{t.title}</h1><p>{t.subtitle}</p><p>{t.context}</p></header>
    <section className="notice"><strong>{t.fixture}</strong></section>
    <div className="phases">
      <section><h2>{t.beforeTitle}</h2><p>{t.before}</p></section>
      <section><h2>{t.afterTitle}</h2><p>{t.after}</p></section>
    </div>
    <section>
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
        <h3>{t.fields}</h3>
        <dl>{fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{display(value)}</dd></div>)}</dl>
        <h3>{t.lines}</h3>
        <div className="table-wrap"><table>
          <thead><tr>{[t.lineNo, t.itemCode, t.description, t.quantity, t.unitPrice, t.amount].map((label) => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{invoice.lines.map((line, index) => <tr key={`${line.line_no}-${index}`}>
            {[line.line_no, line.item_code, line.description, line.quantity, line.unit_price, line.amount].map((value, i) => <td key={i}>{display(value)}</td>)}
          </tr>)}</tbody>
        </table></div>
        <button type="button" disabled={!!loading} onClick={() => void verify()}>{t.verify}</button>
      </>}
    </section>
    {result && <section>
      <h2>{t.result}</h2>
      <p><strong>{t.outcome}: {result.outcome}</strong> — {t.outcomes[result.outcome]}</p>
      <p><strong>{t.approver}:</strong> {t.approvers[result.approver.split(" (")[0]]} ({result.approver})</p>
      <h3>{t.wht}</h3>
      {result.withholding_tax ? <dl>
        <div><dt>{t.rate}</dt><dd>{display(result.withholding_tax.rate_pct)}%</dd></div>
        <div><dt>{t.whtAmount}</dt><dd>{display(result.withholding_tax.amount)} {invoice?.currency}</dd></div>
        <div><dt>{t.netPayable}</dt><dd>{display(result.withholding_tax.net_payable)} {invoice?.currency}</dd></div>
      </dl> : <p>{t.unavailable}</p>}
      <h3>{t.checks}</h3>
      <ul className="checks">{result.checks.map((check, index) => <li key={`${check.id}-${index}`}>
        <strong>{check.id} · {t.section} {check.section} · {t.status[check.status as keyof typeof t.status] ?? check.status}</strong>
        <p>{t.checkDescriptions[check.id]?.[check.status] ?? t.unknownCheck}</p>
        <details><summary>{t.original}</summary><p>{check.detail}</p></details>
      </li>)}</ul>
    </section>}
  </main>;
}

createRoot(document.getElementById("root")!).render(<App />);
