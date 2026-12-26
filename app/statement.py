"""Reads a CSV or XLSX bank statement into a simple list of transactions."""
import csv
import io
import re
from datetime import date, datetime

MAX_ROWS = 5000
# Column names used by different banks. Add yours here if it isn't recognised.
ALIASES = {
    "date": ["date", "txn date", "transaction date", "value date", "tran date", "post date"],
    "narration": ["narration", "description", "particulars", "remarks", "details",
                  "transaction details", "transaction remarks"],
    "debit": ["debit", "withdrawal", "withdrawals", "withdrawal amt", "withdrawal amount",
              "debit amount", "dr"],
    "credit": ["credit", "deposit", "deposits", "deposit amt", "deposit amount",
               "credit amount", "cr"],
    "amount": ["amount", "transaction amount"],
    "drcr": ["dr/cr", "cr/dr", "type"],
}
DATE_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%d-%m-%y", "%d/%m/%y", "%d-%b-%Y", "%d-%b-%y",
                "%d %b %Y", "%Y-%m-%d", "%d.%m.%Y"]


class ColumnsNotFound(Exception):
    def __init__(self, headers):
        super().__init__("Could not find the statement columns")
        self.headers = headers


def read_rows(filename, data: bytes):
    if filename.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        rows = []
        for row in sheet.iter_rows(values_only=True):
            rows.append(list(row))
            if len(rows) >= MAX_ROWS:
                break
        return rows
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return [row for _, row in zip(range(MAX_ROWS), csv.reader(io.StringIO(text)))]


def clean_header(cell):
    text = re.sub(r"\(.*?\)|[.₹]", " ", str(cell or "").lower())
    return " ".join(text.split())


def find_columns(rows, mapping=None):
    """Banks put titles above the table, so search the first 40 rows for headers."""
    for i, row in enumerate(rows[:40]):
        names = [clean_header(c) for c in row]
        columns = {}
        for field, aliases in ALIASES.items():
            wanted = [clean_header(mapping[field])] if mapping and mapping.get(field) else aliases
            for alias in wanted:
                if alias in names:
                    columns[field] = names.index(alias)
                    break
        has_amounts = ("debit" in columns and "credit" in columns) or (
            "amount" in columns and "drcr" in columns)
        if "date" in columns and "narration" in columns and has_amounts:
            return i, columns
    best = max(rows[:40], key=lambda r: sum(bool(c) for c in r), default=[])
    raise ColumnsNotFound([str(c) for c in best if c])


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = re.sub(r"\s+\d{1,2}:\d{2}.*$", "", str(value or "").strip())  # drop times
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
    rows = read_rows(filename, data)
    header_at, columns = find_columns(rows, mapping)
    transactions, skipped = [], 0
    for number, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        def cell(field):
            i = columns.get(field)
            return row[i] if i is not None and i < len(row) else None

        if "debit" in columns:
            debit, credit = parse_amount(cell("debit")), parse_amount(cell("credit"))
        else:
            amount = parse_amount(cell("amount"))
            is_debit = str(cell("drcr") or "").strip().lower().startswith("d")
            debit, credit = (amount, 0.0) if is_debit else (0.0, amount)
        when = parse_date(cell("date"))
        if not when or not (debit or credit):
            skipped += any(bool(c) for c in row)
            continue
        transactions.append({"row": number, "date": when, "debit": debit, "credit": credit,
                             "narration": str(cell("narration") or "").strip()[:200]})
    return transactions, skipped
