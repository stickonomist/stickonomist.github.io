"""Pull the promises that sit beside a company's debt from SEC EDGAR.

For each ticker in TICKERS, this reads the company's XBRL "company facts"
from the SEC and keeps four reported figures, each with its history:

  debt        long-term debt, as reported
  guarantees  maximum exposure under guarantees the company has given
  purchase    unconditional purchase obligations (must-pay contracts)
  leases      leases signed but not yet started

Nothing is estimated or calculated. When a company does not tag a figure,
it is recorded as missing so the page can say "read the filing" instead of
showing zero.

Run:  python tools/iou-check/scripts/fetch_iou.py
Env:  SEC_USER_AGENT  contact string the SEC asks for (name + email)
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

TICKERS = [
    "NVDA", "MSFT", "ORCL", "META", "AMZN", "GOOGL", "AAPL", "TSLA",
    "AVGO", "AMD", "CRWV", "IBM", "DELL", "SMCI", "MU",
]

# How each company is named on the page (the SEC's own names are in capitals).
DISPLAY = {
    "NVDA": "Nvidia", "MSFT": "Microsoft", "ORCL": "Oracle", "META": "Meta",
    "AMZN": "Amazon", "GOOGL": "Alphabet", "AAPL": "Apple", "TSLA": "Tesla",
    "AVGO": "Broadcom", "AMD": "AMD", "CRWV": "CoreWeave", "IBM": "IBM",
    "DELL": "Dell", "SMCI": "Super Micro", "MU": "Micron",
}

USER_AGENT = os.environ.get("SEC_USER_AGENT") or "Stickonomist IOU Check stickonomist.github.io"
OUT = Path(__file__).resolve().parents[1] / "data" / "companies.json"

# Preferred tags first. If none of these is reported, a pattern search over
# every taxonomy the company files in (including its own custom tags) runs.
CATEGORIES = {
    "debt": {
        "tags": [
            "LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
            "LongTermNotesPayable", "NotesPayableNoncurrent", "SeniorNotesNoncurrent",
            "DebtLongtermAndShorttermCombinedAmount",
        ],
        "pattern": None,
    },
    "guarantees": {
        "tags": ["GuaranteeObligationsMaximumExposure"],
        "pattern": re.compile(r"Guarantee.*MaximumExposure", re.I),
    },
    "purchase": {
        "tags": [
            "UnrecordedUnconditionalPurchaseObligationBalanceSheetAmount",
            "PurchaseObligation",
            "LongTermPurchaseCommitmentAmount",
        ],
        "pattern": re.compile(r"^(Unrecorded)?UnconditionalPurchaseObligation(Amount|BalanceSheetAmount)?$|^PurchaseObligations?$", re.I),
    },
    "leases": {
        "tags": [],
        "pattern": re.compile(r"Lease.*NotYetCommenced(?!.*(Term|Period|Duration))", re.I),
    },
}

FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code in (429, 503) and attempt < 2:
                time.sleep(2 + attempt * 3)
                continue
            raise
    return None


def series_for(entries):
    """One value per period end, keeping the most recently filed figure."""
    by_end = {}
    for e in entries:
        if e.get("form") not in FORMS or "start" in e:
            continue  # instant (balance-sheet date) values from 10-K/10-Q only
        prev = by_end.get(e["end"])
        if prev is None or e.get("filed", "") > prev.get("filed", ""):
            by_end[e["end"]] = e
    out = []
    for end in sorted(by_end):
        e = by_end[end]
        out.append({
            "end": end,
            "value": e["val"],
            "form": e.get("form"),
            "filed": e.get("filed"),
            "accn": e.get("accn"),
        })
    return out


def usd_entries(concept):
    units = concept.get("units", {})
    return units.get("USD") or []


def pick(facts, spec):
    """Return (taxonomy, tag, label, series) for the best-reported tag, or None."""
    candidates = []
    for tag in spec["tags"]:
        for tax, concepts in facts.items():
            if tag in concepts:
                candidates.append((tax, tag, concepts[tag]))
    if not candidates and spec["pattern"] is not None:
        for tax, concepts in facts.items():
            if tax == "dei":
                continue
            for tag, concept in concepts.items():
                if spec["pattern"].search(tag) and usd_entries(concept):
                    candidates.append((tax, tag, concept))
    best = None
    for tax, tag, concept in candidates:
        s = [p for p in series_for(usd_entries(concept)) if p["value"] > 0]
        if not s:
            continue
        # Prefer the tag with the most recent period; on a tie, the earlier
        # (preferred) candidate wins.
        if best is None or s[-1]["end"] > best[3][-1]["end"]:
            best = (tax, tag, concept.get("label") or tag, s)
    return best


def main():
    try:
        tickers = get_json("https://www.sec.gov/files/company_tickers.json")
    except urllib.error.HTTPError as err:
        # "::error::" lines show up as annotations on the GitHub Actions run.
        print(f"::error::SEC ticker list returned HTTP {err.code}. "
              "If this is 403, set the repository variable SEC_USER_AGENT to a name and contact email.")
        sys.exit(1)
    cik_by_ticker = {row["ticker"].upper(): int(row["cik_str"]) for row in tickers.values()}

    companies = []
    for ticker in TICKERS:
        cik = cik_by_ticker.get(ticker)
        if cik is None:
            print(f"{ticker}: not found in SEC ticker list", file=sys.stderr)
            continue
        time.sleep(0.25)  # stay well under the SEC's 10 requests a second
        try:
            data = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        except urllib.error.HTTPError as err:
            print(f"::warning::{ticker}: SEC returned HTTP {err.code}")
            continue
        facts = data.get("facts", {})
        record = {"ticker": ticker, "cik": cik, "name": data.get("entityName", ticker),
                  "display": DISPLAY.get(ticker, data.get("entityName", ticker)), "items": {}}
        for key, spec in CATEGORIES.items():
            found = pick(facts, spec)
            if found is None:
                record["items"][key] = None
                continue
            tax, tag, label, s = found
            record["items"][key] = {"taxonomy": tax, "tag": tag, "label": label, "history": s[-12:]}
        # A figure last reported long before the company's newest one is out of
        # date (the company stopped tagging it), so treat it as not tagged.
        ends = [v["history"][-1]["end"] for v in record["items"].values() if v]
        if ends:
            newest = max(ends)
            cutoff = f"{int(newest[:4]) - 1}{newest[4:]}"  # one year before the newest figure
            for key, v in record["items"].items():
                if v and v["history"][-1]["end"] < cutoff:
                    print(f"{ticker}: dropping stale {key} ({v['history'][-1]['end']})")
                    record["items"][key] = None
        companies.append(record)
        got = [k for k, v in record["items"].items() if v]
        print(f"{ticker}: {record['name']} -> {', '.join(got) or 'nothing tagged'}")

    if not companies:
        print("No companies fetched; leaving the existing data file untouched.", file=sys.stderr)
        sys.exit(1)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "source": "SEC EDGAR XBRL company facts (data.sec.gov)",
        "companies": companies,
    }
    OUT.write_text(json.dumps(payload, indent=1) + "\n")
    print(f"Wrote {len(companies)} companies to {OUT}")


if __name__ == "__main__":
    main()
