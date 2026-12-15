"""Data pipeline for the unstructured data (earnings-call transcripts).

    S3 raw/transcripts/  ->  local folder  ->  re-train topic model  ->  results into MySQL
                                                                   ->  results file back to S3
                                                                   ->  TOPIC_SHIFT alerts

Run from the web app (Data pipeline page) or from the terminal:
    python pipeline.py                 check for new transcripts; re-train only if there are new ones
    python pipeline.py --force         re-train even if nothing is new
    python pipeline.py --load-existing load the Part 3 results (run nmf12_v1) without re-training
A scheduler (e.g. cron) can run `python pipeline.py` every night, so new data
is handled with no human action.
"""
import argparse
from pathlib import Path
from ml.prepare_transcripts import TICKERS
import os
import re
import subprocess
import sys
from datetime import datetime

import pandas as pd
from sqlalchemy import func, insert, select

import config
import services
from models import (CallTopicWeight, DataAsset, Document, ModelRun, ModelTopic, SessionLocal,
                    Underlying, document_output)

BUCKET_PREFIX = f"s3://{config.S3_BUCKET}"


# ---------------------------------------------------------------------------
# Step 1: get the newest raw files from the data lake
# ---------------------------------------------------------------------------
def sync_from_s3(log=print) -> int:
    """Download transcripts that are in S3 raw/transcripts/ but not yet on this machine."""
    if not config.UPLOAD_TO_S3:
        return 0
    try:
        import boto3
        s3 = boto3.client("s3")
        new = 0
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=config.S3_BUCKET, Prefix="raw/transcripts/"):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if not key.endswith(".txt"):
                    continue
                local = os.path.join(config.TRANSCRIPTS_DIR, *key.split("/")[2:])
                if not os.path.exists(local):
                    os.makedirs(os.path.dirname(local), exist_ok=True)
                    s3.download_file(config.S3_BUCKET, key, local)
                    new += 1
                    log(f"Downloaded from S3: {key}")
        return new
    except Exception as e:  # no boto3 / no credentials / no network: keep going with local files
        log(f"S3 sync skipped ({type(e).__name__}: {e})")
        return 0


def transcript_files():
    return sorted(str(path) for ticker in TICKERS
                  for path in (Path(config.TRANSCRIPTS_DIR) / ticker).glob("*.txt"))


# ---------------------------------------------------------------------------
# Step 2: decide whether the model needs re-training
# ---------------------------------------------------------------------------
def covered_files(s, run_id: int) -> set:
    """File names of the calls that the given run has scored."""
    rows = s.execute(select(DataAsset.FileName).distinct()
                     .join(Document, Document.AssetId == DataAsset.AssetId)
                     .join(CallTopicWeight, CallTopicWeight.DocumentId == Document.DocumentId)
                     .where(CallTopicWeight.RunId == run_id)).scalars().all()
    return set(rows)


def find_new_transcripts(s):
    run = services.latest_run(s)
    files = [os.path.basename(f) for f in transcript_files()]
    if run is None:
        return files, None
    covered = covered_files(s, run.RunId)
    return [f for f in files if f not in covered], run


# ---------------------------------------------------------------------------
# Step 3: re-train with the bundled Part 3 scripts
# ---------------------------------------------------------------------------
def retrain(log=print):
    for cmd in config.RETRAIN_COMMANDS:
        log(f"Running: python {' '.join(cmd)}")
        r = subprocess.run([sys.executable] + cmd, cwd=config.ML_PROJECT_DIR,
                           env={**os.environ, "TRANSCRIPTS_DIR": config.TRANSCRIPTS_DIR},
                           capture_output=True, text=True)
        for line in (r.stdout or "").strip().splitlines()[-5:]:
            log(f"   {line}")
        if r.returncode != 0:
            raise RuntimeError(f"{cmd[0]} failed:\n{(r.stderr or '')[-1500:]}")


# ---------------------------------------------------------------------------
# Step 4: load the results into MySQL
# ---------------------------------------------------------------------------
def read_topic_terms(k: int, output_dir) -> dict:
    """Top terms per topic from topic_terms.csv, if its layout can be recognised."""
    path = os.path.join(output_dir, "topic_terms.csv")
    try:
        df = pd.read_csv(path)
        tcol = next(c for c in df.columns if "topic" in c.lower())
        wcol = next(c for c in df.columns if "term" in c.lower() and c != tcol)
        topics = df[tcol].astype(str).str.extract(r"(\d+)")[0].astype(int)
        if topics.min() == 0:
            topics = topics + 1                      # 0-based ids -> 1..k
        df = df.assign(_t=topics)
        return {int(t): ", ".join(map(str, g[wcol].head(6))) for t, g in df.groupby("_t") if 1 <= t <= k}
    except Exception:
        return {}


def upload_to_s3(local_path: str, key: str, log=print) -> bool:
    if not config.UPLOAD_TO_S3:
        return False
    try:
        import boto3
        boto3.client("s3").upload_file(local_path, config.S3_BUCKET, key)
        log(f"Uploaded {os.path.basename(local_path)} to {BUCKET_PREFIX}/{key}")
        return True
    except Exception as e:
        log(f"S3 upload skipped ({type(e).__name__}: {e})")
        return False


def next_run_name(s, k: int) -> str:
    n = s.scalar(select(func.count()).select_from(ModelRun).where(ModelRun.RunName.like(f"nmf{k}_v%")))
    return f"nmf{k}_v{n + 1}"


def load_outputs(s, run_name=None, reference=False, log=print) -> ModelRun:
    output_dir = config.REFERENCE_DIR if reference else config.MODEL_OUTPUT_DIR
    csv_path = os.path.join(output_dir, "call_topic_weights.csv")
    df = pd.read_csv(csv_path)
    topic_cols = sorted((c for c in df.columns if re.fullmatch(r"topic_\d+", c)), key=lambda c: int(c[6:]))
    k = len(topic_cols)
    run_name = run_name or (config.REFERENCE_RUN if reference else next_run_name(s, k))
    now = datetime.now().replace(microsecond=0)

    # Lineage: register the results file as a DERIVED asset (the Part 3 file is already in S3)
    key = f"processed/transcript_topics/{run_name}/call_weights/call_topic_weights.csv"
    uri = f"{BUCKET_PREFIX}/{key}"
    asset = s.scalars(select(DataAsset).where(DataAsset.S3URI == uri)).first()
    if asset is None and (reference or upload_to_s3(csv_path, key, log)):
        asset = DataAsset(S3URI=uri, FileName="call_topic_weights.csv", DataType="MODEL_OUTPUT",
                          FileFormat="CSV", AssetStage="DERIVED",
                          Source=f"TF-IDF + NMF topic model ({k} topics)", DateCollected=now)
        s.add(asset)
        s.flush()

    run = ModelRun(RunName=run_name, Algorithm="TF-IDF + NMF", NumTopics=k, NumCalls=len(df),
                   TrainedAt=now, OutputAssetId=asset.AssetId if asset else None)
    s.add(run)
    s.flush()

    terms = read_topic_terms(k, output_dir)
    for t in range(1, k + 1):
        label = (config.REFERENCE_LABELS.get(t) if reference else None) or \
                (f"Topic {t}: " + ", ".join(terms[t].split(", ")[:3]) if t in terms else f"Topic {t}")
        s.add(ModelTopic(RunId=run.RunId, TopicNo=t, Label=label[:100], TopTerms=terms.get(t)))
    s.flush()

    # Catalog the calls: preload existing transcript assets and their documents in
    # two queries instead of two queries per call
    tickers = {u.Ticker: u for u in s.scalars(select(Underlying)).all()}
    assets = {a.S3URI: a for a in s.scalars(select(DataAsset).where(DataAsset.DataType == "TRANSCRIPT")).all()}
    docs = {d.AssetId: d for d in s.scalars(select(Document).where(
        Document.AssetId.in_([a.AssetId for a in assets.values()] or [0]))).all()}

    weight_rows, doc_ids = [], []
    for row in df.itertuples(index=False):
        rec = row._asdict()
        ticker, fname = str(rec["ticker"]), os.path.basename(str(rec["source_file"]))
        call_date = pd.to_datetime(rec["call_date"]).to_pydatetime()
        t_uri = f"{BUCKET_PREFIX}/raw/transcripts/{ticker}/{fname}"
        a = assets.get(t_uri)
        if a is None:
            a = DataAsset(S3URI=t_uri, FileName=fname, DataType="TRANSCRIPT", FileFormat="TXT",
                          AssetStage="RAW", Source="Hugging Face (jlh-ibm/earnings_call)", DateCollected=now)
            s.add(a)
            s.flush()
            assets[t_uri] = a
        d = docs.get(a.AssetId)
        if d is None:
            d = Document(AssetId=a.AssetId, Title=f"{ticker} earnings call {call_date:%Y-%m-%d}",
                         DatePublished=call_date)
            if ticker in tickers:
                d.underlyings.append(tickers[ticker])
            s.add(d)
            s.flush()
            docs[a.AssetId] = d
        doc_ids.append(d.DocumentId)
        for t, col in enumerate(topic_cols, start=1):
            w = min(max(float(rec[col]), 0.0), 1.0)
            weight_rows.append({"RunId": run.RunId, "DocumentId": d.DocumentId, "TopicNo": t, "Weight": round(w, 6)})

    # Bulk insert: one multi-row INSERT for all ~900 weights instead of 900 statements
    s.execute(insert(CallTopicWeight), weight_rows)
    if asset is not None:
        linked = set(s.execute(select(document_output.c.DocumentId)
                               .where(document_output.c.OutputAssetId == asset.AssetId)).scalars())
        links = [{"DocumentId": i, "OutputAssetId": asset.AssetId} for i in set(doc_ids) - linked]
        if links:
            s.execute(insert(document_output), links)
    s.commit()
    log(f"Loaded run {run_name}: {len(df)} calls x {k} topics into MySQL")
    return run


# ---------------------------------------------------------------------------
# The whole pipeline
# ---------------------------------------------------------------------------
def run_pipeline(force=False, log=print) -> dict:
    sync_from_s3(log)
    with SessionLocal() as s:
        new, run = find_new_transcripts(s)
    files = transcript_files()
    if not files:
        raise ValueError(
            "No transcripts available. S3 sync may have failed, "
            "and no local transcript files were found. "
            f"Expected {config.TRANSCRIPTS_DIR}/<ticker>/*.txt for {TICKERS}."
        )

    if not new and not force:
        log(f"No new transcripts: run {run.RunName if run else '-'} is up to date.")
        return {"retrained": False, "new_files": [], "alerts": 0}

    log(f"{len(new)} new transcript(s): " + ", ".join(new[:10]) + (" ..." if len(new) > 10 else ""))
    log(f"Training on all {len(files)} calls from {config.TRANSCRIPTS_DIR}")
    retrain(log)
    with SessionLocal() as s:
        run = load_outputs(s, log=log)
        alerts = services.detect_topic_shifts(s, run.RunId, log)
    return {"retrained": True, "new_files": new, "run": run.RunName, "alerts": alerts}


def load_existing(log=print) -> dict:
    with SessionLocal() as s:
        if s.scalars(select(ModelRun).where(ModelRun.RunName == config.REFERENCE_RUN)).first():
            log(f"Run {config.REFERENCE_RUN} is already loaded.")
            return {"run": config.REFERENCE_RUN, "alerts": 0}
        run = load_outputs(s, reference=True, log=log)
        alerts = services.detect_topic_shifts(s, run.RunId, log)
    return {"run": run.RunName, "alerts": alerts}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--force", action="store_true")
    p.add_argument("--load-existing", action="store_true")
    a = p.parse_args()
    print(load_existing() if a.load_existing else run_pipeline(force=a.force))
