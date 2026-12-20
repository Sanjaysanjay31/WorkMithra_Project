"""Evaluate the offline trade resolver or score independently captured predictions."""
import argparse
import json
import sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.matching import canonical_service_groups

# Explicit fixtures separate from the production vocabulary.
LABELS = [
    ("plumber", "ప్లంబర్", "प्लंबर", "leaking tap"),
    ("electrician", "వైరింగ్", "इलेक्ट्रीशियन", "power outage"),
    ("carpenter", "వడ్రంగి", "बढ़ई", "broken cabinet"),
    ("painter", "పెయింటర్", "पेंटर", "paint my wall"),
    ("cleaner", "క్లీనర్", "सफाई", "cleaning"),
    ("gardener", "తోటమాలి", "माली", "trim hedge"),
    ("mechanic", "మెకానిక్", "मैकेनिक", "repair my bike"),
    ("tailor", "టైలర్", "दर्जी", "tailoring"),
    ("cook", "వంటమనిషి", "रसोइया", "cooking"),
    ("ac repair", "ఏసీ", "एसी रिपेयर", "air conditioner"),
]


def fixtures():
    for i, (en, te, hi, indirect) in enumerate(LABELS):
        other = LABELS[(i + 1) % len(LABELS)][0]
        for group, phrases in {
            "en": [f"Book a {en}", f"{en} near me", indirect],
            "te": [f"నాకు {te} కావాలి", f"దగ్గర్లో {te}", f"రేపు {te} కావాలి"],
            "hi": [f"मुझे {hi} चाहिए", f"पास में {hi}", f"कल {hi} चाहिए"],
            "mixed": [f"{en} కావాలి", f"Need {te} today", f"{en} चाहिए"],
            "typo": [en[:-1] + "x", en[1:]],
            "ambiguous": [f"{en} or {other}?", f"compare {other} and {en}"],
        }.items():
            for j, phrase in enumerate(phrases):
                yield f"{group}-{i}-{j}", group, phrase, None if group == "ambiguous" else en


def evaluate(predictions=None):
    counts, hits = Counter(), Counter()
    cases = list(fixtures())
    if predictions is not None and set(predictions) != {row[0] for row in cases}:
        raise ValueError("Provide one prediction per fixture ID, including null for abstentions")
    for key, group, text, label in cases:
        if predictions is None:
            domains = canonical_service_groups(text)
            result = next(iter(domains)) if len(domains) == 1 else None
        else:
            result = predictions[key]
        counts[group] += 1
        hits[group] += result == label
    return counts, hits


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--export", type=Path, help="Write ID to prompt JSON for blind inference")
    options.add_argument("--predictions", type=Path, help="Score ID to lowercase domain or null JSON")
    args = parser.parse_args()
    if args.export:
        with args.export.open("x", encoding="utf8") as output:
            json.dump({k: t for k, _, t, _ in fixtures()}, output, ensure_ascii=False, indent=2)
    else:
        print("External predictions" if args.predictions else "Offline trade resolver")
        counts, hits = evaluate(json.loads(args.predictions.read_text("utf8")) if args.predictions else None)
        for group, count in counts.items():
            print(group, hits[group], "/", count)
        print("Total", sum(hits.values()), "/", sum(counts.values()))
