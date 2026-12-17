# The IOU Check

A Stickonomist tool: type a ticker and see a company's long-term debt next to the promises it discloses beside it (guarantees, must-pay purchase obligations, and leases signed but not yet started). Live at https://stickonomist.github.io/tools/iou-check/

## How it works

- `scripts/fetch_iou.py` reads each company's XBRL "company facts" from the SEC (data.sec.gov) and writes `data/companies.json`. Figures are as reported. Nothing is estimated. When a company doesn't tag a figure, it's stored as missing so the page says "read the filing" instead of showing zero.
- `.github/workflows/iou-check-data.yml` runs the script every Monday, on demand (Actions tab, "Run workflow"), and whenever the script changes, then commits the new data.
- `index.html` is a static page that reads the data file. No server, no keys.

## Changing the company list

Edit `TICKERS` and `DISPLAY` at the top of `scripts/fetch_iou.py` and push. The workflow refreshes the data.

## SEC contact

The SEC asks every automated request to carry a contact. Add a repository variable `SEC_USER_AGENT` (Settings > Secrets and variables > Actions > Variables), for example `Stickonomist you@example.com`.

Education only, not financial advice.
