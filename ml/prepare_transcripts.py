"""Clean earnings calls and save passages for a later topic model."""

import os
import csv
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = Path(os.environ.get("TRANSCRIPTS_DIR", ROOT.parent / "data/transcripts"))
OUTPUT = ROOT / "outputs/transcripts"
TICKERS = ("AAPL", "MSFT", "AMZN", "NVDA")


def read_sections(path):
    headings = {
        "presentation": "presentation",
        "presentation summary": "presentation_summary",
        "questions and answers": "qa",
    }
    sections = {}
    section = None
    operator = False
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = re.sub(r"<Sync\b[^>]*>", "", line).strip()
        heading = line.lower()
        if heading in {"definitions", "disclaimer"}:
            break
        if section == "qa" and re.search(
            r"a replay of (today.s|this) call will be available|"
            r"members of the press with additional questions can contact",
            heading,
        ):
            break
        if heading in headings:
            section = headings[heading]
            sections[section] = []
            operator = False
        elif re.search(r"\[\d+\]$", line):
            operator = bool(re.match(r"^Operator\s+\[", line, re.IGNORECASE))
        elif section and line and not operator and not re.fullmatch(r"[-=]+", line):
            sections[section].append(line)
    return sections


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    passages = []
    calls = Counter()
    for ticker in TICKERS:
        for path in sorted((SOURCE / ticker).glob("*.txt")):
            date = datetime.strptime(path.stem.rsplit("-", 1)[0], "%Y-%b-%d").date()
            sections = read_sections(path)
            if not sections.get("qa"):
                raise ValueError(f"No Q&A text found in {path.name}")
            calls[ticker] += 1
            passage_number = 0
            for section, lines in sections.items():
                words = " ".join(lines).split()
                # Balance the final passage with the others instead of leaving a tiny tail.
                chunks = (len(words) + 349) // 350
                for chunk in range(chunks):
                    start = chunk * len(words) // chunks
                    end = (chunk + 1) * len(words) // chunks
                    passage_number += 1
                    passages.append(
                        (ticker, date.isoformat(), path.name, section, passage_number,
                         end - start, " ".join(words[start:end]))
                    )

    if not passages:
        raise ValueError(f"No supported transcripts under {SOURCE}. Expected ticker/*.txt")

    with (OUTPUT / "passages.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["ticker", "call_date", "source_file", "section", "passage",
                         "word_count", "text"])
        writer.writerows(passages)

    print("Ticker  Calls  Presentation  Summary  Q&A  Total")
    for ticker in TICKERS:
        counts = Counter(row[3] for row in passages if row[0] == ticker)
        print(f"{ticker:6} {calls[ticker]:5} {counts['presentation']:13} "
              f"{counts['presentation_summary']:8} {counts['qa']:4} {counts.total():6}")


if __name__ == "__main__":
    main()
