"""Reads a CSV or XLSX bank statement into a simple list of transactions."""
import csv
import io
import json
import re
import zipfile
from datetime import date, datetime

MAX_ROWS = 5000
MAX_XLSX_UNCOMPRESSED = 20_000_000
MAX_XLSX_MEMBERS = 200
# Column names used by different banks. Add yours here if it isn't recognised.
ALIASES = {
    # ``date`` remains as a legacy mapping key. New callers should map the
    # semantically distinct transaction_date and value_date fields.
    "date": ["date", "txn date", "transaction date", "tran date", "post date", "transaction dt"],
    "transaction_date": ["transaction date", "txn date", "tran date", "transaction dt",
                         "posting date", "post date"],
    "value_date": ["value date", "value dt", "valuedate"],
    "narration": ["narration", "description", "particulars", "remarks", "details",
                  "transaction details", "transaction remarks", "transaction description", "transaction particulars"],
    "debit": ["debit", "withdrawal", "withdrawals", "withdrawal amt", "withdrawal amount",
              "debit amount", "dr"],
    "credit": ["credit", "deposit", "deposits", "deposit amt", "deposit amount",
               "credit amount", "cr"],
    "amount": ["amount", "transaction amount"],
    "drcr": ["dr/cr", "cr/dr", "type", "transaction type", "debit/credit", "dr cr"],
    "reference": ["reference", "reference number", "ref no", "utr", "rrn", "transaction id", "txn id",
                  "upi reference", "upi transaction id", "upi txn id", "imps reference",
                  "imps transaction reference", "neft reference", "rtgs reference"],
    "balance": ["balance", "available balance", "running balance", "closing balance"],
}
DATE_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%d-%m-%y", "%d/%m/%y", "%d-%b-%Y", "%d-%b-%y",
                "%d %b %Y", "%Y-%m-%d", "%d.%m.%Y"]


class ColumnsNotFound(Exception):
    def __init__(self, headers):
        super().__init__("Could not find the statement columns")
        self.headers = headers


class RowLimitError(Exception):
    """Raised rather than silently truncating a statement above MAX_ROWS."""


class WorkbookLimitError(Exception):
    """Raised for malformed or overly expansive XLSX archives."""


def read_rows(filename, data: bytes):
    if filename.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                members = archive.infolist()
                total_size = sum(member.file_size for member in members)
                if len(members) > MAX_XLSX_MEMBERS or total_size > MAX_XLSX_UNCOMPRESSED:
                    raise WorkbookLimitError("Workbook expands beyond the safe processing limit")
                if any(member.file_size > 1_000_000 and member.compress_size == 0
                       or member.compress_size and member.file_size / member.compress_size > 1000
                       for member in members):
                    raise WorkbookLimitError("Workbook contains an unusually compressed entry")
        except zipfile.BadZipFile as error:
            raise WorkbookLimitError("Invalid XLSX archive") from error
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            if not book.worksheets:
                return []
            sheet = max(book.worksheets, key=lambda ws: sum(
                any(value is not None and str(value).strip() for value in row)
                for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 40), values_only=True)))
            rows = []
            for row in sheet.iter_rows(values_only=True):
                rows.append(list(row))
                if len(rows) > MAX_ROWS:
                    raise RowLimitError(f"Statement exceeds {MAX_ROWS} rows")
            return rows
        finally:
            book.close()
    text = None
    for encoding in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("Unsupported CSV text encoding")
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for row in csv.reader(io.StringIO(text), dialect):
        rows.append(row)
        if len(rows) > MAX_ROWS:
            raise RowLimitError(f"Statement exceeds {MAX_ROWS} rows")
    return rows


def clean_header(cell):
    text = re.sub(r"\(.*?\)|[.₹]", " ", str(cell or "").lower())
    return " ".join(text.split())


def reference_namespace(header, explicit=None):
    """Return provenance category from a source label, never from guessed digits."""
    if explicit:
        value = re.sub(r"[^A-Z0-9_]", "", str(explicit).upper())
        return value if value in {"BANKREF", "UTR", "RRN", "UPI", "IMPS", "NEFT", "RTGS",
                                 "TXNID", "CHEQUE", "AMBIGUOUS"} else "BANKREF"
    name = clean_header(header)
    matched = [namespace for marker, namespace in (("utr", "UTR"), ("rrn", "RRN"), ("upi", "UPI"),
                ("imps", "IMPS"), ("neft", "NEFT"), ("rtgs", "RTGS")) if marker in name]
    if len(matched) > 1:
        return "AMBIGUOUS"
    if matched:
        return matched[0]
    if "transaction id" in name or "txn id" in name:
        return "TXNID"
    if "cheque" in name or "check number" in name:
        return "CHEQUE"
    return "BANKREF"


def find_columns(rows, mapping=None):
    """Find transaction/value date separately and retain legacy ``date`` mapping support."""
    mapping = mapping or {}
    for i, row in enumerate(rows[:40]):
        names = [clean_header(c) for c in row]
        columns = {}
        for field, aliases in ALIASES.items():
            if field in {"date", "transaction_date", "value_date"}:
                continue
            explicit_index = mapping.get(f"{field}_index")
            if (explicit_index is not None and str(explicit_index).isdigit()
                    and int(explicit_index) < len(names)):
                columns[field] = int(explicit_index)
                continue
            wanted = [clean_header(mapping[field])] if mapping and mapping.get(field) else aliases
            for alias in wanted:
                if alias in names:
                    columns[field] = names.index(alias)
                    break
        transaction_index = mapping.get("transaction_date_index")
        if transaction_index is not None and str(transaction_index).isdigit() and int(transaction_index) < len(names):
            columns["transaction_date"] = int(transaction_index)
        transaction_header = mapping.get("transaction_date") or mapping.get("date")
        if "transaction_date" not in columns and transaction_header:
            wanted = clean_header(transaction_header)
            if wanted in names:
                columns["transaction_date"] = names.index(wanted)
        else:
            for alias in ("transaction date", "txn date", "tran date", "transaction dt",
                          "posting date", "post date"):
                if alias in names:
                    columns["transaction_date"] = names.index(alias)
                    break
            if "transaction_date" not in columns and "date" in names:
                columns["transaction_date"] = names.index("date")
        value_index = mapping.get("value_date_index")
        if value_index is not None and str(value_index).isdigit() and int(value_index) < len(names):
            columns["value_date"] = int(value_index)
        value_header = mapping.get("value_date")
        if "value_date" not in columns and value_header:
            wanted = clean_header(value_header)
            if wanted in names:
                columns["value_date"] = names.index(wanted)
        else:
            for alias in ALIASES["value_date"]:
                if alias in names:
                    columns["value_date"] = names.index(alias)
                    break
        has_amounts = ("debit" in columns and "credit" in columns) or (
            "amount" in columns and "drcr" in columns)
        if ("transaction_date" in columns or "value_date" in columns) and "narration" in columns and has_amounts:
            return i, columns
    best = max(rows[:40], key=lambda r: sum(bool(c) for c in r), default=[])
    raise ColumnsNotFound([str(c) for c in best if c])


def date_mapping(rows, header_at, columns, mapping=None):
    """Describe date-column provenance and whether transaction-date meaning is verified."""
    mapping = mapping or {}
    headers = rows[header_at]
    date_headers = []
    for index, value in enumerate(headers):
        name = clean_header(value)
        if name in set(ALIASES["transaction_date"] + ALIASES["value_date"] + ["date"]):
            date_headers.append({"header": str(value or ""), "column_index": index})

    def detail(field):
        index = columns.get(field)
        if index is None:
            return {"source_header": None, "column_index": None, "mapping_method": "missing"}
        normalized = clean_header(headers[index])
        explicit_semantic = normalized in {"transaction date", "txn date", "tran date", "transaction dt"}
        duplicate_name = sum(clean_header(value) == normalized for value in headers) > 1
        manually_confirmed = str(mapping.get("transaction_date_confirmed", "")).lower() in {"true", "yes", "1"}
        explicitly_mapped = "transaction_date" in mapping or "transaction_date_index" in mapping
        exact_index_mapping = "transaction_date_index" in mapping
        verified = (field == "transaction_date" and (not duplicate_name or exact_index_mapping)
                    and (explicit_semantic or manually_confirmed))
        if field == "value_date":
            confidence, verified = "header_label", True
        elif duplicate_name and not exact_index_mapping:
            confidence = "duplicate_header_requires_confirmation"
        elif manually_confirmed:
            confidence = "user_confirmed"
        elif explicit_semantic:
            confidence = "explicit_transaction_date_header"
        elif explicitly_mapped:
            confidence = "explicit_mapping_requires_semantic_confirmation"
        else:
            confidence = "requires_user_confirmation"
        mapped = (field in mapping or f"{field}_index" in mapping
                  or (field == "transaction_date" and "date" in mapping))
        return {"source_header": str(headers[index] or ""), "column_index": index,
                "mapping_method": "operator" if mapped else "alias",
                "confidence": confidence, "verified": verified}

    transaction = detail("transaction_date")
    value = detail("value_date")
    if transaction.get("column_index") == value.get("column_index") and value.get("column_index") is not None:
        transaction["confidence"] = "same_column_used_for_both_requires_confirmation"
        transaction["verified"] = False
    return {"transaction_date": transaction, "value_date": value,
            "date_headers": date_headers,
            "requires_user_confirmation": not transaction.get("verified", False)}


def parse_date(value, date_format=None):
    """Parse a date without guessing the order of ambiguous numeric dates.

    Banks with an ambiguous numeric convention must pass an explicit strptime
    format (for example ``%d/%m/%Y``) in the statement mapping.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = re.sub(r"\s+\d{1,2}:\d{2}.*$", "", str(value or "").strip())  # drop times
    if date_format:
        try:
            return datetime.strptime(text, date_format).date()
        except ValueError:
            # Explicit bank formats must not make ISO, Excel dates, or other
            # unambiguous supported formats stop working.
            if re.fullmatch(r"\d{1,2}([./-])\d{1,2}\1\d{2,4}", text):
                return None
    numeric = re.fullmatch(r"(\d{1,2})([./-])(\d{1,2})\2(\d{2,4})", text)
    if numeric:
        first, second, year = int(numeric.group(1)), int(numeric.group(3)), numeric.group(4)
        if first <= 12 and second <= 12:
            return None
        fmt = ("%d" + numeric.group(2) + "%m" + numeric.group(2) +
               ("%Y" if len(year) == 4 else "%y")) if first > 12 else (
               "%m" + numeric.group(2) + "%d" + numeric.group(2) +
               ("%Y" if len(year) == 4 else "%y"))
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def parse_amount(value):
    if isinstance(value, (int, float)):
        return abs(round(float(value), 2))
    text = re.sub(r"(?i)inr|rs\.?|₹|,|\s|dr|cr", "", str(value or ""))
    try:
        return abs(round(float(text), 2))
    except ValueError:
        return 0.0


def parse(filename, data, mapping=None):
    """Return (transactions, number_of_rows_skipped)."""
    if filename.lower().endswith(".json"):
        try:
            payload = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Invalid UTF-8 JSON statement") from error
        source_rows = payload.get("transactions") if isinstance(payload, dict) else payload
        if not isinstance(source_rows, list):
            raise ValueError("JSON statement must contain a transaction list")
        if len(source_rows) > MAX_ROWS:
            raise RowLimitError(f"Statement exceeds {MAX_ROWS} rows")
        transactions, skipped = [], 0
        for number, txn in enumerate(source_rows, 1):
            if not isinstance(txn, dict):
                skipped += 1
                continue
            mapping = mapping or {}
            transaction_raw = txn.get("transaction_date") or txn.get("date")
            value_raw = txn.get("value_date")
            tx_format = mapping.get("transaction_date_format") or mapping.get("date_format")
            val_format = mapping.get("value_date_format") or mapping.get("date_format")
            transaction_when = parse_date(transaction_raw, tx_format)
            value_when = parse_date(value_raw, val_format)
            when = transaction_when or value_when
            debit_raw, credit_raw = txn.get("debit"), txn.get("credit")
            if debit_raw is None and credit_raw is None and txn.get("transaction_amount") is not None:
                amount = parse_amount(txn["transaction_amount"])
                direction = str(txn.get("cr_dr") or "").strip().lower()
                if direction.startswith("d"):
                    debit_raw = amount
                elif direction.startswith("c"):
                    credit_raw = amount
            debit, credit = parse_amount(debit_raw), parse_amount(credit_raw)
            if when is None or not (debit or credit):
                skipped += 1
                continue
            narration = str(txn.get("description") or txn.get("narration") or "").strip()[:200]
            tx_verified = "transaction_date" in txn or "transaction_date" in mapping
            transactions.append({"row": number, "date": transaction_when,
                                 "transaction_date": transaction_when, "value_date": value_when,
                                 "source_date_value": transaction_raw,
                                 "value_date_source_value": value_raw,
                                 "transaction_date_source": "transaction_date" if "transaction_date" in txn else "date",
                                 "value_date_source": "value_date" if value_raw is not None else None,
                                 "transaction_date_mapping_confidence": (
                                     "user_confirmed" if mapping.get("transaction_date_confirmed") else
                                     "explicit_transaction_date_header" if "transaction_date" in txn else
                                     "requires_user_confirmation"),
                                 "transaction_date_verified": bool(tx_verified),
                                 "debit": debit, "credit": credit,
                                 "narration": narration,
                                 "reference": str(txn.get("reference") or txn.get("transaction_id")
                                                  or txn.get("cheque_no") or "")[:40],
                                 "reference_namespace": reference_namespace(
                                     "reference", txn.get("reference_namespace") or
                                     ("TXNID" if txn.get("transaction_id") else
                                      "CHEQUE" if txn.get("cheque_no") else mapping.get("reference_namespace"))),
                                 "reference_source_header": "reference" if txn.get("reference") else
                                 "transaction_id" if txn.get("transaction_id") else
                                 "cheque_no" if txn.get("cheque_no") else "",
                                 "balance": parse_amount(txn.get("balance", txn.get("available_balance")))
                                            if txn.get("balance", txn.get("available_balance")) is not None else None,
                                 "parse_warnings": (["missing_description"] if not narration else [])})
        return transactions, skipped
    rows = read_rows(filename, data)
    mapping = mapping or {}
    header_at, columns = find_columns(rows, mapping)
    dates = date_mapping(rows, header_at, columns, mapping)
    transactions, skipped = [], 0
    for number, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        def cell(field):
            i = columns.get(field)
            return row[i] if i is not None and i < len(row) else None

        if "debit" in columns:
            debit, credit = parse_amount(cell("debit")), parse_amount(cell("credit"))
        else:
            amount = parse_amount(cell("amount"))
            direction = str(cell("drcr") or "").strip().lower()
            if direction.startswith("d"):
                debit, credit = amount, 0.0
            elif direction.startswith("c"):
                debit, credit = 0.0, amount
            else:
                skipped += any(bool(c) for c in row)
                continue
        transaction_raw = cell("transaction_date")
        value_raw = cell("value_date")
        tx_format = mapping.get("transaction_date_format") or mapping.get("date_format")
        val_format = mapping.get("value_date_format") or mapping.get("date_format")
        transaction_when = parse_date(transaction_raw, tx_format)
        value_when = parse_date(value_raw, val_format)
        when = transaction_when or value_when
        if not when or not (debit or credit):
            skipped += any(bool(c) for c in row)
            continue
        transactions.append({"row": number, "date": transaction_when,
                             "transaction_date": transaction_when, "value_date": value_when,
                             "source_date_value": transaction_raw,
                             "value_date_source_value": value_raw,
                             "transaction_date_source": dates["transaction_date"]["source_header"],
                             "value_date_source": dates["value_date"]["source_header"],
                             "transaction_date_mapping_confidence": dates["transaction_date"].get("confidence", "missing"),
                             "transaction_date_verified": dates["transaction_date"].get("verified", False),
                             "date_mapping": dates,
                             "debit": debit, "credit": credit,
                             "narration": str(cell("narration") or "").strip()[:200],
                             "reference": str(cell("reference") or "").strip()[:40],
                             "reference_namespace": reference_namespace(
                                 rows[header_at][columns["reference"]] if "reference" in columns else None,
                                 mapping.get("reference_namespace")),
                             "reference_source_header": str(
                                 rows[header_at][columns["reference"]] or "") if "reference" in columns else "",
                             "balance": parse_amount(cell("balance")) if cell("balance") not in (None, "") else None,
                             "parse_warnings": (["missing_description"] if not str(cell("narration") or "").strip() else [])})
    return transactions, skipped


def processing_report(transactions, skipped):
    """Summarize accepted, ignored, duplicate and review-worthy parsed rows."""
    keys = [(t["date"], t["debit"], t["credit"], t["narration"], t.get("reference", ""))
            for t in transactions]
    date_info = transactions[0].get("date_mapping") if transactions else None
    return {"rows_accepted": len(transactions), "rows_ignored": skipped,
            "rows_requiring_review": sum(bool(t.get("parse_warnings")) for t in transactions),
            "possible_duplicate_rows": len(keys) - len(set(keys)),
            "date_mapping": date_info}


def review_diagnostics(rows, header_at, columns, transactions, mapping=None):
    """Return row-number-only parser findings; never echo source cell contents."""
    mapping = mapping or {}
    accepted = {int(txn["row"]): txn for txn in transactions}
    blank_rows, unparsed_rows, accepted_issues = [], [], []
    nonempty_count = 0
    transaction_format = mapping.get("transaction_date_format") or mapping.get("date_format")
    value_format = mapping.get("value_date_format") or mapping.get("date_format")

    for row_number, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        if not any(str(value or "").strip() for value in row):
            blank_rows.append(row_number)
            continue
        nonempty_count += 1
        txn = accepted.get(row_number)
        if txn:
            issues = []
            if txn.get("transaction_date") is None:
                issues.append("transaction_date_missing_or_unparsed")
            if not str(txn.get("narration") or "").strip():
                issues.append("description_missing")
            if issues:
                accepted_issues.append({"row": row_number, "issues": issues})
            continue

        def cell(field):
            index = columns.get(field)
            return row[index] if index is not None and index < len(row) else None

        reasons = []
        if (parse_date(cell("transaction_date"), transaction_format) is None
                and parse_date(cell("value_date"), value_format) is None):
            reasons.append("date_missing_or_unparsed")
        if "debit" in columns:
            amount = parse_amount(cell("debit")) + parse_amount(cell("credit"))
        else:
            amount = parse_amount(cell("amount"))
            direction = str(cell("drcr") or "").strip().lower()
            if not (direction.startswith("d") or direction.startswith("c")):
                reasons.append("direction_missing_or_unrecognized")
        if amount <= 0:
            reasons.append("amount_missing_or_zero")
        unparsed_rows.append({"row": row_number, "reasons": reasons or ["not_parsed"]})

    duplicate_keys = {}
    for txn in transactions:
        key = (txn.get("transaction_date") or txn.get("date"), txn.get("debit", 0),
               txn.get("credit", 0), txn.get("narration", ""), txn.get("reference", ""))
        duplicate_keys.setdefault(key, []).append(int(txn["row"]))
    duplicate_groups = [sorted(group) for group in duplicate_keys.values() if len(group) > 1]

    balance_rows, previous_balance = [], None
    for txn in sorted(transactions, key=lambda item: int(item["row"])):
        balance = txn.get("balance")
        if previous_balance is not None and balance is not None:
            residual = round(previous_balance + float(txn.get("credit", 0) or 0)
                             - float(txn.get("debit", 0) or 0) - float(balance), 2)
            if abs(residual) > 0.02:
                balance_rows.append(int(txn["row"]))
        previous_balance = balance

    return {"source_nonempty_rows": nonempty_count,
            "accepted_rows": len(transactions), "unparsed_rows": unparsed_rows,
            "blank_rows": blank_rows, "accepted_rows_with_issues": accepted_issues,
            "duplicate_groups": duplicate_groups, "balance_discrepancy_rows": balance_rows,
            "coverage_note": "These checks do not prove that every source transaction was recognized. Compare source rows independently."}
