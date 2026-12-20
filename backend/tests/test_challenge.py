from evaluation.challenge import case, evaluate, metrics
from evaluation.intent import evaluate as intents, fixtures


def test_challenge_labels_and_metrics():
    assert metrics([1, 2, 3], {1}) == [1, 1, 1/3, 1, 1, 1]
    assert metrics([1, 2, 3, 4], {4}) == [0, 0, 0, 0, .25, 0]
    for i in range(1000, 1040):
        _, workers, relevant = case(i)
        assert 12 <= len(workers) <= 40 and relevant
        assert len(workers) - len(relevant) >= 3
    scores, promotions = evaluate(range(1000, 1040))
    assert promotions > 0
    assert scores["explore"][1] >= 80
    assert scores["explore"][0] > scores["nearest"][0]


def test_multilingual_intents():
    counts, hits = intents()
    assert len(set(row[0] for row in fixtures())) == sum(counts.values()) == 160
    for group in ("hi", "te", "mixed", "ambiguous"):
        assert hits[group] == counts[group]
    assert intents({k: label for k, _, _, label in fixtures()})[1] == counts
