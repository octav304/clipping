from app.services.analysis import rules, scoring
from app.services.analysis.engine import _dedupe, _shingles, _windows
from app.services.analysis.sentences import build_sentences, silence_ratio

from .conftest import words


def seg(ws, speaker=None):
    return [{"words": ws, "speaker": speaker}]


def test_sentences_split_on_punctuation_and_keep_timing():
    ws = words("Salut tuturor. Astăzi vorbim despre bani! Ești gata?")
    s = build_sentences(seg(ws))
    assert [x["text"] for x in s] == ["Salut tuturor.", "Astăzi vorbim despre bani!", "Ești gata?"]
    assert s[0]["start"] == ws[0]["s"] and s[-1]["end"] == ws[-1]["e"]
    assert [x["i"] for x in s] == [0, 1, 2]


def test_sentences_split_on_long_pause_and_speaker_change():
    ws = words("fără punct aici dar pauză lungă apoi continuăm", gap_after={3: 2.0})
    assert len(build_sentences(seg(ws))) == 2
    a = [{"words": words("bună ziua"), "speaker": "A"}, {"words": words("salut", start=3), "speaker": "B"}]
    assert len(build_sentences(a)) == 2


def test_silence_ratio_detects_gaps():
    ws = words("unu doi trei patru cinci șase", gap_after={2: 3.0})
    s = build_sentences(seg(ws))
    assert silence_ratio(s, 0, len(s) - 1) > 0.2
    tight = build_sentences(seg(words("unu doi trei patru cinci șase.")))
    assert silence_ratio(tight, 0, 0) < 0.05


def test_weights_normalise_and_ignore_garbage():
    w = scoring.normalize_weights({"hook": 50, "bogus": 99, "story": -3, "value": None})
    assert abs(sum(w.values()) - 1) < 1e-9 and "bogus" not in w
    assert w["hook"] > w["story"] >= 0
    assert abs(sum(scoring.normalize_weights(None).values()) - 1) < 1e-9


def test_score_is_weighted_and_penalised():
    sub = {"hook": 80, "context": 70, "standalone": 70, "interest": 60, "story": 50, "value": 60}
    good, info = scoring.score_candidate(sub, {}, duration=40, preferred=40, silence_ratio=0.0, words_per_sec=2.5, first_word="Prima")
    assert 0 < good <= 100 and info["penalties"] == {}
    bad, binfo = scoring.score_candidate(sub, {}, duration=80, preferred=40, silence_ratio=0.5, words_per_sec=0.8, first_word="And")
    assert bad < good
    assert {"silence", "slow_speech", "starts_mid_thought", "off_preferred_duration"} <= set(binfo["penalties"])
    heavy_hook, _ = scoring.score_candidate({"hook": 100}, {"hook": 100, "story": 0, "value": 0, "interest": 0, "standalone": 0},
                                            duration=40, preferred=40, silence_ratio=0, words_per_sec=2.5, first_word="x")
    assert heavy_hook == 100.0


def test_score_clamps_bad_llm_numbers():
    s, info = scoring.score_candidate({"hook": 999, "story": "abc", "interest": None, "value": -5}, {}, duration=30, preferred=30,
                                      silence_ratio=0, words_per_sec=2.5, first_word="x")
    assert 0 <= s <= 100 and info["dimensions"]["hook"] == 100 and info["dimensions"]["story"] == 0


def test_rules_propose_respects_duration_bounds():
    text = " ".join(f"Propoziția numărul {i} are câteva cuvinte aici." for i in range(60))
    sents = build_sentences(seg(words(text)))
    props = rules.propose(sents, 15, 45, 30, 5)
    assert props
    for p in props:
        d = sents[p["b"]]["end"] - sents[p["a"]]["start"]
        assert 15 <= d <= 45


def test_rules_category_detection():
    assert rules.category_of("Care este secretul?") == "question"
    assert rules.category_of("Am pierdut 5000 de euro") in ("fact", "story", "advice")


def test_windows_cover_everything_with_overlap():
    ws = words(" ".join(["cuvânt."] * 400), wps=2.5)
    sents = build_sentences(seg(ws))
    wins = _windows(sents, 180, 30)
    assert wins[0][0] == 0 and wins[-1][1] == len(sents) - 1
    covered = set()
    for a, b in wins:
        covered.update(range(a, b + 1))
    assert covered == set(range(len(sents)))


def test_dedupe_drops_overlapping_and_near_duplicate_text():
    items = [
        {"start": 10, "end": 40, "score": 80, "text": "cum să economisești bani în fiecare lună fără stres"},
        {"start": 20, "end": 50, "score": 70, "text": "altceva complet diferit despre antrenament și somn"},
        {"start": 100, "end": 130, "score": 60, "text": "cum să economisești bani în fiecare lună fără stres"},
        {"start": 200, "end": 230, "score": 50, "text": "o poveste despre prima mea afacere și ce am greșit"},
    ]
    out = _dedupe([dict(i) for i in items], [])
    starts = {i["start"] for i in out}
    assert 10 in starts and 20 not in starts   # overlap with a better one
    assert 100 not in starts                    # same text as a better one
    assert 200 in starts
    assert _shingles("a b c d e f") != set()
