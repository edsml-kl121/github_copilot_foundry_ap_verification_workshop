"""Provenance for the deterministic workshop verification result."""

import json

from src.scripts.verify import (
    CONTOSO_TAX_ID, PRICE_TOLERANCE_PCT, TOTAL_TOLERANCE_PCT,
    TOTAL_TOLERANCE_THB, VAT_RATE,
)


class CapturedDatabase:
    """Record the rows and parameters of the engine's actual read-only queries."""

    def __init__(self, connection):
        self.connection = connection
        self.queries = []

    def execute(self, sql, parameters=()):
        cursor = self.connection.execute(sql, parameters)
        rows = cursor.fetchall()
        self.queries.append({
            "sql": sql, "parameters": list(parameters),
            "columns": [column[0] for column in cursor.description],
            "row_count": len(rows), "rows": [dict(row) for row in rows],
        })
        return CapturedCursor(rows)


class CapturedCursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


def enrich_result(result, invoice, sample_key, queries):
    def sample(field, value, unit=None, amount_type=None, index=None):
        path = f".{field}" if index is None else f".lines[{index}].{field}"
        source = {
            "kind": "sample_json" if sample_key else "request",
            "filename": "ground_truth.json" if sample_key else None,
            "path": f"${json.dumps(sample_key, ensure_ascii=False)}{path}" if sample_key else f"$.invoice{path}",
            "ocr": False,
        }
        # Bracket notation identifies the PDF-named key inside the JSON, not PDF evidence.
        if sample_key:
            source["path"] = f"$[{json.dumps(sample_key, ensure_ascii=False)}]{path}"
        return {"field": field, "value": value, "unit": unit, "amount_type": amount_type,
                "record_id": invoice["invoice_number"], "source": source}

    line_query = next((i for i, q in enumerate(queries) if "FROM po_lines l" in q["sql"]), None)
    vendor_queries = [i for i, q in enumerate(queries) if "FROM vendors" in q["sql"]]
    po_query = next((i for i, q in enumerate(queries) if "FROM purchase_orders" in q["sql"]), None)

    def database(field, value, table, column, row_key, query_index, unit=None, amount_type=None):
        return {"field": field, "value": value, "unit": unit, "amount_type": amount_type,
                "record_id": str(row_key), "source": {"kind": "database", "column": f"{table}.{column}",
                "row_key": row_key, "query_index": query_index}}

    def missing(table, query_indexes):
        return {"field": table, "value": None, "unit": None, "amount_type": None, "record_id": None,
                "source": {"kind": "database", "column": table, "row_key": None,
                           "query_indexes": query_indexes, "query_index": query_indexes[-1]}}

    vendor_query = vendor_queries[-1] if vendor_queries else None
    vendor = queries[vendor_query]["rows"][0] if vendor_query is not None and queries[vendor_query]["rows"] else None
    po = queries[po_query]["rows"][0] if po_query is not None and queries[po_query]["rows"] else None
    po_rows = queries[line_query]["rows"] if line_query is not None else []
    matched = []
    unmatched = []
    for index, item in enumerate(invoice["lines"]):
        row = next((r for r in po_rows if item.get("item_code") and r["item_code"] == item["item_code"]), None)
        if row is None:
            row = next((r for r in po_rows if r["line_no"] == item["line_no"]), None)
        (matched if row else unmatched).append((index, item, row))

    def po_value(row, column, unit=None, amount_type=None):
        source_column = "grn_lines.quantity_received" if column == "received" else f"po_lines.{column}"
        value = database(column, row[column], "po_lines", column,
                         {"po_number": invoice.get("po_number"), "line_no": row["line_no"]},
                         line_query, unit, amount_type)
        value["source"]["column"] = source_column
        if column == "received":
            value["source"]["aggregation"] = "SUM(grn_lines.quantity_received)"
        return value

    def policy(field, value):
        return {"field": field, "value": value, "unit": None, "amount_type": None,
                "record_id": "Contoso_AP_Invoice_Policy.pdf",
                "source": {"kind": "rule", "document": "Contoso_AP_Invoice_Policy.pdf", "page": None}}

    def comparison(left, right, calculations=None):
        return {"sides": [left, right], "calculations": calculations or []}

    def calculation(field, value, formula, inputs, unit, threshold=None):
        return {"field": field, "value": value, "formula": formula, "inputs": inputs,
                "unit": unit, "threshold": threshold, "source": {"kind": "calculated"}}

    currency = invoice.get("currency")
    price_checks = iter((index, item, row) for index, item, row in matched
                        if abs(round((item["unit_price"] - row["unit_price"]) / row["unit_price"] * 100 + 1e-10, 2)) > PRICE_TOLERANCE_PCT)
    quantity_checks = iter((index, item, row) for index, item, row in matched if item["quantity"] > row["received"])
    missing_lines = iter(unmatched)
    for check in result["checks"]:
        check["policy"] = {"check_id": check["id"], "section": check["section"],
                           "document": "Contoso_AP_Invoice_Policy.pdf", "page": None}
        check["comparisons"] = []
        if check["id"] == "vendor_known":
            row = queries[vendor_query]["rows"][0] if queries[vendor_query]["rows"] else None
            right = (database("tax_id", row["tax_id"], "vendors", "tax_id",
                              {"vendor_id": row["vendor_id"]}, vendor_query)
                     if row else missing("vendors", vendor_queries))
            right["source"]["query_indexes"] = vendor_queries
            check["comparisons"].append({"sides": [sample("vendor_tax_id", invoice.get("vendor_tax_id")), right],
                                         "calculations": []})
            if len(vendor_queries) > 1:
                right_name = (database("vendor_name", row["vendor_name"], "vendors", "vendor_name",
                                       {"vendor_id": row["vendor_id"]}, vendor_query)
                              if row else missing("vendors", vendor_queries))
                check["comparisons"].append(comparison(sample("vendor_name", invoice.get("vendor_name")), right_name))
        elif check["id"] == "po_exists":
            check["comparisons"].append({
                "sides": [sample("po_number", invoice.get("po_number")), missing("purchase_orders", [po_query])],
                "calculations": []})
        elif check["id"] == "required_fields":
            for field in ("invoice_number", "invoice_date", "vendor_tax_id", "total", "vat"):
                check["comparisons"].append(comparison(sample(field, invoice.get(field), currency if field in ("total", "vat") else None,
                                                               "incl_vat" if field == "total" else None),
                                                       policy("required", "จำเป็น")))
        elif check["id"] == "buyer_entity":
            check["comparisons"].append(comparison(sample("buyer_tax_id", invoice.get("buyer_tax_id")),
                                                   policy("buyer_tax_id", CONTOSO_TAX_ID)))
        elif check["id"] == "vendor_status":
            check["comparisons"].append(comparison(database("status", vendor["status"], "vendors", "status",
                                                           {"vendor_id": vendor["vendor_id"]}, vendor_query),
                                                   policy("status", "ไม่ใช่ BLOCKED")))
        elif check["id"] == "bank_account":
            for field in ("bank_account", "bank_name"):
                check["comparisons"].append(comparison(sample(field, invoice.get(field)),
                    database(field, vendor[field], "vendors", field, {"vendor_id": vendor["vendor_id"]}, vendor_query)))
        elif check["id"] == "duplicate":
            invoice_queries = [i for i, q in enumerate(queries) if "FROM invoices" in q["sql"]]
            for field, query_index in zip(("invoice_number", "total"), invoice_queries):
                q = queries[query_index]
                left = sample(field, invoice.get(field), currency if field == "total" else None,
                              "incl_vat" if field == "total" else None)
                if q["rows"]:
                    for row in q["rows"]:
                        # The engine returns identifiers and dates, but not total_amount or invoice_id.
                        right = database("invoice_number", row["invoice_number"], "invoices", "invoice_number",
                                         {"vendor_id": vendor["vendor_id"], "invoice_number": row["invoice_number"],
                                          "invoice_date": row["invoice_date"], "status": row["status"]}, query_index)
                        check["comparisons"].append(comparison(left, right))
                else:
                    check["comparisons"].append(comparison(left, missing("invoices", [query_index])))
            check["comparisons"].append(comparison(sample("invoice_date", invoice["invoice_date"]),
                                                   policy("duplicate_window_days", 30)))
        elif check["id"] == "po_vendor":
            check["comparisons"].append(comparison(
                database("vendor_id", vendor["vendor_id"], "vendors", "vendor_id", {"vendor_id": vendor["vendor_id"]}, vendor_query),
                database("vendor_id", po["vendor_id"], "purchase_orders", "vendor_id", {"po_number": po["po_number"]}, po_query)))
        elif check["id"] in ("unit_price", "quantity") or (check["id"] == "line_match" and check["status"] == "PASS"):
            pairs = ([next(price_checks)] if check["id"] == "unit_price" else
                     [next(quantity_checks)] if check["id"] == "quantity" else matched)
            for index, item, row in pairs:
                for field in (("unit_price",) if check["id"] == "unit_price" else
                              ("quantity",) if check["id"] == "quantity" else ("unit_price", "quantity")):
                    left = sample(field, item[field], currency if field == "unit_price" else "หน่วย",
                                  "pre_vat" if field == "unit_price" else None, index)
                    right = po_value(row, "unit_price" if field == "unit_price" else "received",
                                     currency if field == "unit_price" else "หน่วย",
                                     "pre_vat" if field == "unit_price" else None)
                    calcs = []
                    if field == "unit_price":
                        variance = round(item["unit_price"] - row["unit_price"] + 1e-10, 2)
                        percent = round((item["unit_price"] - row["unit_price"]) / row["unit_price"] * 100 + 1e-10, 2)
                        calcs = [calculation("variance_amount", variance, "invoice.unit_price - po_lines.unit_price", [left, right], currency),
                                 calculation("variance_pct", percent, "(invoice.unit_price - po_lines.unit_price) / po_lines.unit_price × 100",
                                             [left, right], "%", PRICE_TOLERANCE_PCT)]
                    entry = comparison(left, right, calcs)
                    entry["item_code"] = row["item_code"]
                    check["comparisons"].append(entry)
            if not check["comparisons"]:
                check["comparisons"].append(comparison(policy("invoice_lines", "ไม่มีรายการ"), policy("po_lines", "ไม่มีรายการให้เปรียบเทียบ")))
        elif check["id"] == "line_match":
            index, item, _ = next(missing_lines)
            entry = comparison(sample("item_code", item.get("item_code"), index=index),
                               missing("po_lines", [line_query]))
            entry["item_code"] = item.get("item_code")
            check["comparisons"].append(entry)
        elif check["id"] == "subtotal":
            inputs = []
            for index, item, row in matched:
                inputs.extend([sample("quantity", item["quantity"], "หน่วย", index=index),
                               po_value(row, "received", "หน่วย"), po_value(row, "unit_price", currency, "pre_vat")])
            if not inputs:
                inputs.append(policy("matched_lines", "ไม่มีรายการที่จับคู่ได้"))
            expected = round(sum(min(item["quantity"], row["received"]) * row["unit_price"] for _, item, row in matched) + 1e-10, 2)
            left = sample("subtotal", invoice["subtotal"], currency, "pre_vat")
            expected_calc = calculation("expected_subtotal", expected, "Σ min(invoice.quantity, received) × po_lines.unit_price",
                                        inputs, currency, f"min({TOTAL_TOLERANCE_PCT}% × expected_subtotal, {TOTAL_TOLERANCE_THB} THB)")
            expected_side = {**expected_calc, "amount_type": "pre_vat", "record_id": invoice.get("po_number")}
            diff = calculation("variance_amount", round(invoice["subtotal"] - expected + 1e-10, 2),
                               "invoice.subtotal - expected_subtotal", [left, expected_side], currency,
                               f"min({TOTAL_TOLERANCE_PCT}% × expected_subtotal, {TOTAL_TOLERANCE_THB} THB)")
            check["comparisons"].append(comparison(left, expected_side, [expected_calc, diff]))
        elif check["id"] == "vat":
            subtotal = sample("subtotal", invoice["subtotal"], currency, "pre_vat")
            calc = calculation("expected_vat", round(invoice["subtotal"] * VAT_RATE + 1e-10, 2),
                               f"invoice.subtotal × {VAT_RATE * 100:g}%", [subtotal], currency, "1 THB")
            check["comparisons"].append(comparison(sample("vat", invoice["vat"], currency),
                                                   {**calc, "amount_type": None, "record_id": invoice["invoice_number"]}, [calc]))
    if result["withholding_tax"] and vendor:
        total = sample("total", invoice["total"], currency, "incl_vat")
        subtotal = sample("subtotal", invoice["subtotal"], currency, "pre_vat")
        rate = database("wht_rate_pct", vendor["wht_rate_pct"], "vendors", "wht_rate_pct",
                        {"vendor_id": vendor["vendor_id"]}, vendor_query, "%")
        wht = calculation("withholding_tax", result["withholding_tax"]["amount"],
                          "round(invoice.subtotal × vendors.wht_rate_pct / 100, 2)", [subtotal, rate], currency)
        result["net_payable_calculation"] = calculation(
            "net_payable", result["withholding_tax"]["net_payable"], "invoice.total - withholding_tax",
            [total, {**wht, "amount_type": None, "record_id": invoice["invoice_number"]}], currency)
    else:
        result["net_payable_calculation"] = None
    result["database_queries"] = queries
    return result
