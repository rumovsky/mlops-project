import argparse
import csv
import hashlib
import json
from pathlib import Path
from time import perf_counter

from sklearn.metrics import average_precision_score, confusion_matrix, precision_score, recall_score
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier

from app.model import FEATURES, score


def dump(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Train and export the equipment classifier")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    with args.data.open(newline="", encoding="utf-8-sig") as handle:
        data = list(csv.DictReader(handle))
    rows = [[float(row[column]) for column in FEATURES.values()] for row in data]
    labels = [int(row["Machine failure"]) for row in data]
    train, test = train_test_split(range(len(rows)), test_size=0.25, stratify=labels, random_state=42)
    classifier = DecisionTreeClassifier(max_depth=6, min_samples_leaf=15, class_weight="balanced", random_state=42)
    start = perf_counter()
    classifier.fit([rows[index] for index in train], [labels[index] for index in train])
    training_seconds = perf_counter() - start

    tree = classifier.tree_
    nodes = []
    for index in range(tree.node_count):
        if tree.children_left[index] < 0:
            counts = tree.value[index][0]
            nodes.append({"score": float(counts[1] / counts.sum())})
        else:
            nodes.append({"feature": int(tree.feature[index]), "threshold": float(tree.threshold[index]),
                          "left": int(tree.children_left[index]), "right": int(tree.children_right[index])})
    model = {"features": list(FEATURES), "threshold": 0.5, "nodes": nodes}
    model["version"] = "tree-" + hashlib.sha256(json.dumps(model, sort_keys=True).encode()).hexdigest()[:10]

    probabilities = classifier.predict_proba([rows[index] for index in test])[:, 1]
    expected = [labels[index] for index in test]
    predicted = probabilities >= model["threshold"]
    replay = []
    for index, probability in zip(test, probabilities):
        features = dict(zip(FEATURES, rows[index]))
        assert abs(score(model, features) - probability) < 1e-12
        replay.append({"machine": f"M-{1 + (index % 3):02d}", "features": features,
                       "actual_failure": bool(labels[index])})
    counts = confusion_matrix(expected, predicted, labels=[0, 1]).ravel()
    metrics = {
        "model_version": model["version"], "train_count": len(train), "test_count": len(test),
        "test_failures": sum(expected), "precision": float(precision_score(expected, predicted)),
        "recall": float(recall_score(expected, predicted)),
        "average_precision": float(average_precision_score(expected, probabilities)),
        "fit_seconds": round(training_seconds, 4),
        "confusion": dict(zip(("tn", "fp", "fn", "tp"), map(int, counts))),
        "dataset_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
    }
    args.output.mkdir(parents=True, exist_ok=True)
    dump(args.output / "model.json", model)
    dump(args.output / "metrics.json", metrics)
    dump(args.output / "replay.json", replay)
    print(json.dumps(metrics, ensure_ascii=False))


if __name__ == "__main__":
    main()
