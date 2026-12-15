"""Fit an NMF model to earnings-call Q&A passages."""

import argparse
from pathlib import Path

import joblib
import pandas as pd
from sklearn.decomposition import NMF
from sklearn.feature_extraction.text import TfidfVectorizer
from threadpoolctl import threadpool_limits

root = Path(__file__).resolve().parent
folder = root / "outputs" / "transcripts"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--topics", type=int, choices=[5, 10, 12], default=12)
topic_count = parser.parse_args().topics

passages = pd.read_csv(folder / "passages.csv")
if topic_count == 12:
    folder = folder / "twelve_topics"
else:
    experiment = "five_topics" if topic_count == 5 else "ten_topics"
    folder = root / "archive" / "transcript_experiments" / experiment
folder.mkdir(parents=True, exist_ok=True)
qa = passages.loc[passages["section"] == "qa"].reset_index(drop=True)

vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=3)
features = vectorizer.fit_transform(qa["text"])
model = NMF(n_components=topic_count, init="nndsvda", random_state=42, max_iter=500)
with threadpool_limits(limits=1):
    weights = model.fit_transform(features)

# Normalize each topic's term weights before comparing topics within a passage.
weights = weights * model.components_.sum(axis=1)
shares = pd.DataFrame(weights, columns=[f"topic_{i + 1}" for i in range(topic_count)])
shares = shares.div(shares.sum(axis=1).replace(0, float("nan")), axis=0)
pd.concat([qa.drop(columns="text"), shares], axis=1).to_csv(
    folder / "qa_topic_weights.csv", index=False
)

terms = vectorizer.get_feature_names_out()
top_terms = []
examples = []
for i, component in enumerate(model.components_):
    topic = f"topic_{i + 1}"
    top = component.argsort()[-10:][::-1]
    for rank, index in enumerate(top, start=1):
        top_terms.append((topic, rank, terms[index], component[index]))
    # Use absolute topic contribution to find passages with strong evidence.
    strongest = pd.Series(weights[:, i]).nlargest(5)
    for rank, (index, weight) in enumerate(strongest.items(), start=1):
        row = qa.loc[index]
        examples.append((topic, rank, row.ticker, row.call_date, row.source_file,
                         row.passage, weight, shares.loc[index, topic], row.text))
    print(f"{topic}: {', '.join(terms[top])}")

pd.DataFrame(top_terms, columns=["topic", "rank", "term", "weight"]).to_csv(
    folder / "topic_terms.csv", index=False
)
pd.DataFrame(examples, columns=[
    "topic", "rank", "ticker", "call_date", "source_file", "passage",
    "topic_weight", "relative_weight", "text",
]).to_csv(folder / "topic_examples.csv", index=False)
joblib.dump(vectorizer, folder / "qa_tfidf.joblib", compress=3)
joblib.dump(model, folder / "qa_nmf.joblib", compress=3)

print(f"Q&A passages: {len(qa)} | TF-IDF features: {features.shape[1]}")
print(f"NMF iterations: {model.n_iter_} | Reconstruction error: {model.reconstruction_err_:.3f}")
print("Passages with topic weights:", shares.notna().all(axis=1).sum())
print("Strongest topic counts:")
print(shares.dropna().idxmax(axis=1).value_counts().sort_index().to_string())
