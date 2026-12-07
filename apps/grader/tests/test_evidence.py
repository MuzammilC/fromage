from datetime import UTC, datetime, timedelta

from fromage_grader.evidence import TranscriptTurn, validate_evidence

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
TRANSCRIPT = [
    TranscriptTurn(0, "examiner", "Vous habitez où, exactement ?", T0),
    TranscriptTurn(1, "candidate", "J'habite à Lyon, près de la gare.", T0 + timedelta(seconds=5)),
    TranscriptTurn(2, "examiner", "Et vous travaillez ?", T0 + timedelta(seconds=12)),
    TranscriptTurn(
        3, "candidate", "Oui, je travaille dans une banque.", T0 + timedelta(seconds=15)
    ),
]


def test_exact_quote_is_matched_to_its_turn_with_timestamp():
    result = validate_evidence(["près de la gare"], TRANSCRIPT)
    assert result.rejected == []
    [ev] = result.valid
    assert (ev.quote, ev.turn_seq, ev.timestamp) == (
        "près de la gare",
        1,
        T0 + timedelta(seconds=5),
    )


def test_full_turn_text_is_a_valid_quote():
    assert validate_evidence(["Oui, je travaille dans une banque."], TRANSCRIPT).rejected == []


def test_altered_punctuation_fails():
    result = validate_evidence(["J'habite à Lyon près de la gare"], TRANSCRIPT)
    assert result.valid == []
    assert [r.quote for r in result.rejected] == ["J'habite à Lyon près de la gare"]


def test_altered_case_fails():
    assert validate_evidence(["j'habite à lyon"], TRANSCRIPT).valid == []


def test_quote_from_the_wrong_speaker_fails():
    result = validate_evidence(["Et vous travaillez ?"], TRANSCRIPT)
    assert result.valid == []
    assert result.rejected[0].reason == "wrong_speaker"


def test_quote_not_in_transcript_fails():
    result = validate_evidence(["Je habite à Paris"], TRANSCRIPT)
    assert result.rejected[0].reason == "not_found"


def test_quote_spanning_two_turns_fails():
    result = validate_evidence(["près de la gare. Oui, je travaille"], TRANSCRIPT)
    assert result.valid == []


def test_empty_quote_fails():
    assert validate_evidence(["", "   "], TRANSCRIPT).valid == []


def test_good_and_bad_quotes_are_split_not_dropped_silently():
    result = validate_evidence(["à Lyon", "à Paris"], TRANSCRIPT)
    assert [e.quote for e in result.valid] == ["à Lyon"]
    assert [r.quote for r in result.rejected] == ["à Paris"]
