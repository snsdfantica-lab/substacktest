# PM Dashboard — desktop setup

A private dashboard for the PM with three tabs:
- **Coverage universe:** price, internal EPS vs street, target and bear prices, broker actions, news, days to earnings.
- **Positions:** each strategy in USD, with its hedge ratio and its correlation to its own benchmark.
- **Hedge performance:** daily and monthly P&L of hedges against core positions.

It runs on **your desktop**, next to a logged-in Bloomberg Terminal, every 15 minutes. It writes
a single file, `dashboard.html`. Nothing is uploaded anywhere.

> **Confidential.** Keep the workbook, `config.yaml`, `history.sqlite` and `dashboard.html` off
> GitHub (they're gitignored). This repository is public: only code lives here.
>
> **Licensing.** The page shows data from your Bloomberg Desktop API session. Confirm with
> compliance that showing it to your PM (also a Terminal user) is within your firm's Bloomberg
> agreement before sharing the file or turning on `serve --lan`.

## 1. Install (once)
1. Install Python 3.11+ from python.org. Tick "Add to PATH".
2. In a terminal, from this repository folder, install the packages:
   ```bash
   pip install -r pm_dashboard/requirements.txt
   ```
3. Install Bloomberg's API package from Bloomberg's own index:
   ```bash
   pip install --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi
   ```

## 2. Preview with made-up data (no Bloomberg needed)
```bash
python -m pm_dashboard.refresh --fake --backfill-days 250
```
Open `pm_dashboard/output/dashboard.html` in a browser.

## 3. Point it at your workbook
1. Either use your existing workbook, or start from the template:
   ```bash
   python -m pm_dashboard.make_template
   ```
   This writes `pm_dashboard/coverage_template.xlsx` with three sheets: **Coverage**,
   **Positions** (with a **Role** column: Core or Hedge) and **Strategies** (one benchmark each).
2. Copy `pm_dashboard/config.example.yaml` to `pm_dashboard/config.yaml` and set:
   - `workbook`: the full path to your workbook
   - `columns`: your workbook's column headers, if they differ from the template's
   - `output_dir`: where `dashboard.html` goes (a shared-drive folder works)
   - `news.sec_user_agent`: your firm name and a work email (the SEC requires one)

## 4. Check the Bloomberg fields (Terminal logged in)
```bash
python -m pm_dashboard.check_bbg
```
It prints every field the dashboard uses. If anything shows **MISSING**, or the broker
"action codes" look unfamiliar, paste the output back to Claude and the mapping will be fixed.

It also writes `pm_dashboard/link_test.html`. Click each link there; the one that opens the
Terminal goes into `config.yaml` as `bloomberg.link_format`. If none work, leave it blank: the
page shows copy buttons instead, which you paste into the Terminal and press `<GO>`.

## 5. First real run
```bash
python -m pm_dashboard.refresh --backfill-days 250
```
`--backfill-days` seeds a year of hedge-vs-core history from **today's** positions. Those rows
are marked *backcast* on the page and are not a track record. Real history builds up from today:
P&L starts the next trading day, because it needs a prior close.

## 6. Schedule it every 15 minutes
1. Edit the two paths at the top of `pm_dashboard/run_refresh.bat`.
2. Open Task Scheduler and choose **Create Task**.
3. **General:** select "Run only when user is logged on". The Terminal session must be yours.
4. **Triggers:** Daily at 07:00, then "Repeat task every 15 minutes for a duration of 12 hours".
   Under Advanced, also restrict it to weekdays.
5. **Actions:** Start a program, pointing to `run_refresh.bat`.
6. **Settings:** select "If the task is already running: Do not start a new instance".

## What happens when…
- **The Terminal is logged out or the PC was off.** The page keeps the last good data with a
  "Stale since …" banner. The next successful run fills any missed trading days from
  Bloomberg closes, marked * on the page.
- **A news source is down.** The rest of the page still updates, and a data warning names the source.
- **You change positions.** The next run picks them up. Daily P&L always uses the holdings at the
  prior close.

## Sharing with the PM
- **Default:** set `output_dir` to a shared folder the PM can open. They open `dashboard.html`
  and refresh it to see new data.
- **Once IT approves a local server:** `python -m pm_dashboard.serve --lan` serves the page at
  `http://<your-pc>:8050/`, and it reloads itself every 15 minutes. It has **no login**, so use
  it only on a trusted office network.
