"""Average passage weights within each call and plot selected topics."""

import argparse
from pathlib import Path

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--topics", type=int, choices=[10, 12], default=12)
topic_count = parser.parse_args().topics
root = Path(__file__).resolve().parent
if topic_count == 12:
    folder = root / "outputs" / "transcripts" / "twelve_topics"
else:
    folder = root / "archive" / "transcript_experiments" / "ten_topics"
weights = pd.read_csv(folder / "qa_topic_weights.csv")
topics = [f"topic_{i}" for i in range(1, topic_count + 1)]
groups = weights.groupby(["ticker", "call_date", "source_file"])
calls = groups[topics].mean()
calls.insert(0, "passages", groups.size())
calls.to_csv(folder / "call_topic_weights.csv")

# These short labels come from reviewing the terms and strongest passages.
panels = {
    "AAPL": {4: "iPhone and inventory", 10: "Services and installed base"},
    "AMZN": {1: "Growth and investment", 7: "Prime and international retail"},
    "MSFT": {3: "Azure and Office"},
    "NVDA": {2: "Data centers", 6: "Gaming and RTX", 8: "Autonomous driving",
             9: "Deep learning"},
}
if topic_count == 12:
    panels["AMZN"] = {1: "Growth and investment", 7: "Advertising and delivery",
                      11: "Prime and international retail"}
    panels["MSFT"] = {3: "Azure and hybrid cloud", 12: "Office 365 subscriptions"}

fig, axes = plt.subplots(2, 2, figsize=(10, 6), sharex=True, sharey=True)
for ax, (ticker, labels) in zip(axes.flat, panels.items()):
    if ticker not in calls.index.get_level_values("ticker"):
        continue
    data = calls.loc[ticker].reset_index()
    dates = pd.to_datetime(data["call_date"])
    for number, label in labels.items():
        ax.plot(dates, data[f"topic_{number}"], marker=".", label=label)
    ax.set_title(ticker)
    ax.set_ylim(0, 1)
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.legend(fontsize=8)
fig.supylabel("Average topic weight within each call")
fig.suptitle(f"Selected issuer topics from the {topic_count}-topic model")
fig.tight_layout()
fig.savefig(folder / "issuer_topics.png")
plt.close(fig)

fig, ax = plt.subplots(figsize=(8, 4))
for ticker in panels:
    if ticker not in calls.index.get_level_values("ticker"):
        continue
    data = calls.loc[ticker].reset_index()
    ax.plot(pd.to_datetime(data["call_date"]), data["topic_5"], marker=".", label=ticker)
ax.set(title="Gross margins and guidance", ylabel="Average topic weight within each call",
       xlabel="Call date", ylim=(0, None))
ax.legend()
ax.yaxis.set_major_formatter(PercentFormatter(1))
fig.tight_layout()
fig.savefig(folder / "gross_margin_topic.png")
plt.close(fig)

print(f"Saved {len(calls)} call averages.")
