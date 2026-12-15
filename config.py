"""Settings for the Options Risk web app. Edit the lines marked EDIT."""
import os
from urllib.parse import quote_plus

# EDIT: your MySQL password (or set the environment variable OPTIONS_DB_PASSWORD)
DB_USER = os.getenv("OPTIONS_DB_USER", "root")
DB_PASSWORD = os.getenv("OPTIONS_DB_PASSWORD", "")
DB_HOST = os.getenv("OPTIONS_DB_HOST", "localhost")
DB_NAME = "options_trading"
DB_URL = f"mysql+pymysql://{DB_USER}:{quote_plus(DB_PASSWORD)}@{DB_HOST}:3306/{DB_NAME}"

# Print every SQL statement the ORM sends (useful for report screenshots)
SQL_ECHO = os.getenv("OPTIONS_SQL_ECHO", "0") == "1"

# Resolve bundled files relative to config.py, regardless of the working directory.
APP_DIR = os.path.dirname(os.path.abspath(__file__))
ML_PROJECT_DIR = os.path.join(APP_DIR, "ml")
TRANSCRIPTS_DIR = os.path.join(APP_DIR, "data", "transcripts")
REFERENCE_DIR = os.path.join(ML_PROJECT_DIR, "reference")
MODEL_OUTPUT_DIR = os.path.join(ML_PROJECT_DIR, "outputs", "transcripts", "twelve_topics")
NUM_TOPICS = 12

# The commands that re-train the model (run inside ML_PROJECT_DIR, in this order)
RETRAIN_COMMANDS = [
    ["prepare_transcripts.py"],
    ["model_transcripts.py", "--topics", str(NUM_TOPICS)],
    ["plot_transcript_topics.py", "--topics", str(NUM_TOPICS)],
]

# S3 data lake
S3_BUCKET = "nyu-options-risk-datalake-2026-157824576898-us-east-2-an"
UPLOAD_TO_S3 = os.getenv("UPLOAD_TO_S3", "1") == "1"   # needs boto3 + AWS credentials

# Pre-trade risk rule: a breach of up to 20% over the limit is FLAGGED (trade
# recorded, risk manager reviews it); a bigger breach is BLOCKED (trade rejected).
BLOCK_IF_OVER = 0.20

# Topic names chosen by reading the passages of the first run (nmf12_v1, Part 3).
# Topic numbers can change after re-training, so later runs are labelled with
# their own top terms instead.
REFERENCE_RUN = "nmf12_v1"
REFERENCE_LABELS = {
    1: "Growth and investment", 2: "Data centers", 3: "Azure and hybrid cloud",
    4: "iPhone and inventory", 5: "Gross margins and product mix", 6: "Gaming and RTX",
    7: "Advertising and delivery", 8: "Autonomous driving", 9: "Deep learning",
    10: "Services and installed base", 11: "Prime and international retail",
    12: "Office 365 subscriptions",
}


