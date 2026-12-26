"""Build labelled bank-narration data for PaisaWapas.

The narrations are SYNTHETIC: generated from templates modelled on common
Indian bank statement formats. They are not real transactions.

    python ml/dataset.py                      # offline, generated data only
    python ml/dataset.py --public-merchants   # also use merchant text from a public dataset
"""
import argparse
import csv
import random
from pathlib import Path

PUBLIC_DATASET = "mitulshah/transaction-categorization"  # MIT licence

NAMES = ["RAVI KUMAR", "PRIYA S", "ARUN M", "KARTHIK R", "DIVYA LAKSHMI", "SURESH BABU",
         "ANITHA", "VIGNESH P", "MEENA", "RAHUL SHARMA", "SNEHA REDDY", "MOHAMMED ALI",
         "JOHN PAUL", "DEEPAK V", "LAVANYA", "GANESH"]
TEST_NAMES = ["HARINI K", "NAVEEN", "POOJA NAIR", "SELVAM", "AMIT VERMA", "KEERTHANA"]

MERCHANTS = ["SWIGGY", "ZOMATO", "AMAZON", "FLIPKART", "IRCTC", "BIGBASKET", "DMART",
             "SARAVANA STORES", "APOLLO PHARMACY", "JIO RECHARGE", "AIRTEL", "UBER",
             "RAPIDO", "BOOKMYSHOW", "MURUGAN STORES", "LAKSHMI TRADERS", "HOTEL ANNAPOORNA"]
TEST_MERCHANTS = ["ZEPTO", "BLINKIT", "OLA", "SRI KRISHNA SWEETS", "KUMAR MEDICALS"]

BANKS = ["HDFC", "ICICI", "SBI", "AXIS", "CANARA", "KOTAK", "INDIAN BANK", "YES BANK"]
BANK_CODES = ["HDFC", "ICIC", "SBIN", "UTIB", "CNRB", "KKBK", "IDIB", "YESB"]
PLACES = ["CHENNAI", "BENGALURU", "HYDERABAD", "SRI CITY", "MADURAI", "COIMBATORE", "TIRUPATI"]
NOTES = ["Payment", "UPI", "NA", "rent", "food", "books", "Sent from app", "fees"]

# The LAST TWO templates of each label are never used for training.
# They measure how the model copes with a format it has not seen.
TEMPLATES = {
    "upi_p2p": [
        "UPI/P2A/{rrn}/{name}/{bank}/{note}",
        "UPI-{name}-{pvpa}-{ifsc}-{rrn}-{note}",
        "UPI/DR/{rrn}/{name}/{code}/{pvpa}/{note}",
        "UPI/{rrn}/{note}/{pvpa}/{bank}",
        "TO TRANSFER-UPI/DR/{rrn}/{name}/{code}/{pvpa}/{note}",
        "MMT UPI {pvpa} {rrn} {name}",
        "UPI OUT/{rrn}/{pvpa}",
        "UPI:{rrn}:{name}:{pvpa}",
    ],
    "upi_merchant": [
        "UPI/P2M/{rrn}/{merchant}/{bank}/{note}",
        "UPI-{merchant}-{mvpa}-{ifsc}-{rrn}-{note}",
        "UPI/DR/{rrn}/{merchant}/{code}/{mvpa}/{note}",
        "UPI/{rrn}/{note}/{mvpa}/{bank}",
        "TO TRANSFER-UPI/DR/{rrn}/{merchant}/{code}/{mvpa}/{note}",
        "MMT UPI {mvpa} {rrn} {merchant}",
        "UPI OUT/{rrn}/{mvpa}",
        "UPI:{rrn}:{merchant}:{mvpa}",
    ],
    "imps": [
        "IMPS/{rrn}/{name}/{bank}/XXXXX{last4}",
        "IMPS-{rrn}-{name}-{code}-XXXXXXXX{last4}-{note}",
        "MMT/IMPS/{rrn}/{note}/{name}/{code}",
        "IMPS/P2A/{rrn}/{name}/{bank}",
        "TO TRANSFER-INB IMPS/{rrn}/{code}-XX{last4}-{name}/{note}",
        "IMPS OUTWARD {rrn} {name}",
        "FT IMPS {name} {rrn}",
    ],
    "atm": [
        "ATW-{bin}XXXXXX{last4}-{atm}-{place}",
        "NWD-{bin}XXXXXX{last4}-{atm}-{place}",
        "ATM WDL-ATM CASH {rrn} {place}",
        "ATM/CASH WDL/{rrn}/{place}",
        "ATM-NFS/CASH WITHDRAWAL/{atm}/{place}",
        "CASH WITHDRAWAL AT ATM {atm} {place}",
        "NFS/{atm}/CASH WDL/{place}",
        "ATM CASH-{atm}-{place}-{date}",
    ],
    "reversal": [
        "UPI-REV-{rrn}",
        "UPI-RET-{rrn}",
        "REV-UPI/{rrn}/{name}",
        "UPI/REV/{rrn}/{mvpa}",
        "UPI/CR/{rrn}/REVERSAL/{code}",
        "IMPS REVERSAL {rrn}",
        "REV/IMPS/{rrn}/{name}",
        "ATW REVERSAL-{bin}XXXXXX{last4}-{atm}",
        "ATM WDL REV {rrn}",
        "REVERSAL OF FAILED TXN {rrn}",
        "{rrn} TXN REVERSED UPI",
        "RVSL/UPI/{rrn}",
    ],
    "other": [
        "NEFT CR-{ifsc}-{merchant}-SALARY-{rrn}",
        "NEFT Dr-{rrn}-{ifsc}-{name}",
        "RTGS/{ifsc}/{name}/{rrn}",
        "ACH D- {merchant} FINANCE-{rrn}",
        "INT.PD:{date} TO {date}",
        "SMS CHARGES FOR QTR {date}",
        "POS {bin}XXXXXX{last4} {merchant} {place}",
        "DEBIT CARD ANNUAL FEE XX{last4}",
        "CASH DEPOSIT SELF {place}",
        "CHQ PAID-{rrn}-{name}",
        "EMI {rrn} {merchant}",
        "NACH/DR/{merchant}/{rrn}",
        "MIN BAL CHARGES {date}",
    ],
}


def digits(rng, n):
    return "".join(rng.choice("0123456789") for _ in range(n))


def fill(template, rng, names, merchants):
    name = rng.choice(names)
    merchant = rng.choice(merchants)
    slug = "".join(c for c in merchant.lower() if c.isalnum()) or "shop"
    person = name.split()[0].lower()
    pvpa = rng.choice([f"{digits(rng, 10)}@ybl", f"{person}{digits(rng, 2)}@oksbi",
                       f"{person}@okicici", f"{digits(rng, 10)}@paytm"])
    mvpa = rng.choice([f"paytmqr{digits(rng, 10)}@paytm", f"q{digits(rng, 9)}@ybl",
                       f"{slug}@icici", f"{slug}.rzp@hdfcbank",
                       f"bharatpe.{digits(rng, 8)}@fbpe", f"gpay-{digits(rng, 11)}@okbizaxis"])
    values = {
        "rrn": digits(rng, 12), "name": name, "merchant": merchant, "pvpa": pvpa, "mvpa": mvpa,
        "bank": rng.choice(BANKS), "code": rng.choice(BANK_CODES),
        "ifsc": f"{rng.choice(BANK_CODES)}000{digits(rng, 4)}", "note": rng.choice(NOTES),
        "last4": digits(rng, 4), "bin": digits(rng, 6), "atm": f"S1AW{digits(rng, 4)}",
        "place": rng.choice(PLACES),
        "date": f"{rng.randint(1, 28):02d}-{rng.randint(1, 12):02d}-2026",
    }
    return template.format(**values)


def public_merchants(limit=300, scan=200_000):
    """Collect Indian transaction descriptions to widen the merchant names."""
    from datasets import load_dataset  # pip install datasets

    rows = load_dataset(PUBLIC_DATASET, split="train", streaming=True)
    found = set()
    for i, row in enumerate(rows):
        if str(row["country"]).strip().upper() == "INDIA":
            found.add(str(row["transaction_description"]).strip().upper()[:30])
        if len(found) >= limit or i >= scan:
            break
    return sorted(found)


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["narration", "label"])
        writer.writerows(rows)


def build(out=None, use_public=False, seed=7):
    rng = random.Random(seed)
    merchants = list(MERCHANTS)
    if use_public:
        extra = public_merchants()
        print(f"added {len(extra)} merchant strings from {PUBLIC_DATASET}")
        merchants += extra

    train, seen, unseen = [], [], []
    for label, templates in TEMPLATES.items():
        known, held_out = templates[:-2], templates[-2:]
        for _ in range(700):
            train.append((fill(rng.choice(known), rng, NAMES, merchants), label))
        for _ in range(100):
            seen.append((fill(rng.choice(known), rng, TEST_NAMES, TEST_MERCHANTS), label))
            unseen.append((fill(rng.choice(held_out), rng, TEST_NAMES, TEST_MERCHANTS), label))
    rng.shuffle(train)

    out = Path(out or Path(__file__).parent / "data")
    out.mkdir(exist_ok=True)
    write(out / "train.csv", train)
    write(out / "test_seen_formats.csv", seen)
    write(out / "test_unseen_formats.csv", unseen)
    print(f"train={len(train)} seen_test={len(seen)} unseen_test={len(unseen)} -> {out}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-merchants", action="store_true")
    build(use_public=parser.parse_args().public_merchants)
