import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("bm", Path(__file__).resolve().parents[2] / "tools" / "benchmark" / "metrics.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


def test_iou_and_matching_is_one_to_one():
    assert M.iou((0, 10), (5, 15)) == 5 / 15 and M.iou((0, 1), (2, 3)) == 0
    picks = [(0, 30), (5, 35), (100, 130)]
    ref = [(2, 32), (101, 129)]
    m = M.match(picks, ref)
    assert len(m) == 2 and {j for _, j, _ in m} == {0, 1}                       # two picks cannot claim the same reference moment


def test_agreement_numbers():
    a = M.agreement([(0, 30), (100, 130), (500, 530)], [(1, 31), (101, 131), (900, 930), (1000, 1030)])
    assert a["recall"] == 0.5 and round(a["precision"], 2) == 0.67 and a["matched"] == 2
    assert M.agreement([], [(0, 1)])["recall"] == 0 and M.agreement([(0, 1)], [])["recall"] is None


def test_spread_exposes_a_model_that_scores_everything_high():
    flat = M.score_spread([92, 93, 91, 92, 94])
    varied = M.score_spread([40, 55, 70, 88, 62])
    assert flat["stdev"] < 2 < varied["stdev"] and flat["share_ge_85"] == 1.0 and varied["share_ge_85"] == 0.2


def test_boundary_quality():
    q = M.boundary_quality(["Și apoi am plecat.", "Bani sunt importanți.", "Aceasta este o propoziție neterminată"])
    assert q["starts_mid_thought"] == 0.33 and q["ends_mid_sentence"] == 0.33
