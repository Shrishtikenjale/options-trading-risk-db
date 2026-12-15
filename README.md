# Options Risk Workflow – Project Part 4

An end-to-end, data-driven workflow application for the Options Trading Risk Database.

```
S3 raw/transcripts ─► pipeline.py ─► re-train TF-IDF + NMF ─► MySQL (MODEL_RUN, MODEL_TOPIC,
                                                         │      CALL_TOPIC_WEIGHT)
                                                         ├─► results CSV back to S3 processed/
                                                         └─► TOPIC_SHIFT rows in RISK_ALERT
                                                                       │
Trader / risk manager ◄── Streamlit web app (app.py) ◄── SQLAlchemy ORM (models.py, services.py)
```

| File | What it does |
|---|---|
| `setup_database.py` | Creates a fresh database and loads demo data in dependency order |
| `config.py` | Settings: MySQL password, folders, risk rule |
| `models.py` | ORM: one Python class per MySQL table |
| `services.py` | Business logic: risk check, trade transaction, alerts, limits, insights, topic-shift detection |
| `pipeline.py` | Data pipeline: sync from S3, detect new transcripts, re-train, load results, raise alerts |
| `app.py` | Web interface with 5 pages |

## Prerequisites

- **Python 3.11 or newer** is recommended, with `pip` and `venv` available.
- **MySQL Server** (tested with 8.4) and an account with permission to drop and recreate `options_trading` and manage its tables. The setup script creates `options_trading` automatically. MySQL Workbench is optional.
- **AWS credentials** are only needed for live access to the team's S3 data lake. The included transcripts and model results support offline use, including retraining.

## Setup (Mac)

1. Start MySQL Server.
2. In Terminal, inside this folder:
   ```
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Set `OPTIONS_DB_USER` (default `root`), `OPTIONS_DB_PASSWORD` and, if needed, `OPTIONS_DB_HOST` (default `localhost`) in your environment or edit the connection settings in `config.py`.
4. **First install or full reset only.** Run `python setup_database.py`. This deletes all existing data in `options_trading` on the configured MySQL server. To keep your data, skip to step 5.
5. Start the app with `UPLOAD_TO_S3=0 streamlit run app.py` unless you have access to the team's AWS data lake. For live S3 access, use `streamlit run app.py`.
6. On page 5, choose **Load Part 3 results** once to populate earnings-call insights.

### Database setup details

The installer runs the physical schema, sample data and tests, model output update,
then Part 4 update. The sample data supplies the Apple document needed for the
output link and already builds the daily summary. To rebuild that summary after
price or document changes, run `sql/p3_refresh_summary.sql` separately in Workbench.

Every setup runs `DROP DATABASE IF EXISTS options_trading` before rebuilding the
schema and loading demo data. This removes saved trades, positions, alerts and
model runs. Starting Streamlit alone preserves the database. After a reset,
repeat step 6 to restore the original model results.

## Running without AWS

**Use this mode if you don't have Boto3 installed or your AWS credentials are
missing or lack permission to access the team's S3 data lake.**

```bash
UPLOAD_TO_S3=0 streamlit run app.py
```

This disables S3 checks, downloads and uploads. **Check transcripts** compares
local filenames with the latest model run in MySQL. Retraining reads the raw
local `.txt` files and saves the results to MySQL.
MySQL is still required. **Load Part 3 results** imports the two CSVs in
`ml/reference/` and needs no raw calls. Load this baseline before the first retraining.

The app automatically finds the 76 included transcripts in `data/transcripts/`
(19 each for AAPL, AMZN, MSFT and NVDA). No path configuration is needed.
**Check transcripts** retrains only when it finds new files. **Force re-training**
always retrains. Both use all available supported calls and import the new
results from `ml/outputs/transcripts/twelve_topics/`.
Generated outputs may contain transcript text. Omit `ml/outputs/` from submissions.

## Automatic operation

`python pipeline.py` re-trains only when new transcripts exist, so it can run unattended, e.g. every night with cron:
```
0 2 * * * cd /path/to/options_risk_app && .venv/bin/python pipeline.py >> pipeline.log 2>&1
```

## Traders and portfolios

On **Submit a trade**, expand **Create new trader profile or portfolio**. Each new
profile or portfolio is selected immediately. Trader emails and portfolio
names must be unique. The optional strategy describes the portfolio.
Set limits for each new portfolio on **Risk alerts & limits** before trading
if you want the risk checks to enforce a threshold. On **Holdings**, choose
a portfolio under **Recent trades** to see its trade history.

## Risk rule

Projected |delta| ≤ limit → recorded. Up to 20% over → recorded and FLAGGED. More than 20% over → BLOCKED.
