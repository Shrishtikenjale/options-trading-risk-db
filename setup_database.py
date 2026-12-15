"""Initialize a fresh options_trading database with the Part 3 and 4 demo data."""
from pathlib import Path

import pymysql
from pymysql.constants import CLIENT

import config

SQL_DIR = Path(__file__).resolve().parent / "sql"
SCRIPTS = (
    "p3_physical_schema.sql",
    "p3_sample_data_and_tests.sql",  # Creates the transcript and refreshes the summary.
    "p3_update_model_outputs.sql",   # Links the existing transcript to its results.
    "p4_schema_update.sql",
    "p4_uc5_quotes.sql",       # Closing quotes and end-of-day limits (UC5).
)


def setup():
    scripts = [(name, (SQL_DIR / name).read_text(encoding="utf-8-sig")) for name in SCRIPTS]
    with pymysql.connect(
        host=config.DB_HOST, user=config.DB_USER, password=config.DB_PASSWORD,
        autocommit=True, client_flag=CLIENT.MULTI_STATEMENTS,
    ) as connection, connection.cursor() as cursor:
        print(f"Resetting options_trading on {config.DB_HOST}. All existing data in this database will be deleted.", flush=True)
        for name, sql in scripts:
            print(f"Running {name}...", flush=True)
            try:
                cursor.execute(sql)
                while cursor.nextset():
                    pass  # Consume test queries and surface errors from later statements.
            except pymysql.MySQLError as exc:
                raise SystemExit(f"{name} failed. Earlier changes may remain. {exc}") from exc
    print("Database ready. On page 5, choose 'Load Part 3 results' to populate insights.")


if __name__ == "__main__":
    try:
        setup()
    except (OSError, ValueError, pymysql.MySQLError) as exc:
        raise SystemExit(f"Setup failed. {exc}") from exc
