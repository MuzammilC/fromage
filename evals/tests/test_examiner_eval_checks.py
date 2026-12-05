"""Each code check with a passing and a failing fixture."""

from fromage_evals.examiner import checks
from fromage_evals.examiner.data import contains_marker, locks, markers_in, resolves
from fromage_evals.examiner.driver import Line

DATA = {
    "trains": [
        {"depart": "08h12", "prix": "21 euros"},
        {"depart": "10h35", "prix": "27 euros"},
    ],
    "reduction": "30 % avec la carte à 49 euros",
    "paiement": "Carte bancaire ou espèces.",
}


def e(text, after_turn, raw=None):
    return Line("examiner", text, after_turn, reason="candidate_turn", raw=raw)


def c(text, number):
    return Line("candidate", text, number)


# --- markers ---


def test_markers_are_canonical():
    assert markers_in("départ à 8 h 12, arrivée 09h48, à 10h") == {"8h12", "9h48", "10h"}
    assert markers_in("21 euros, 39,20 €, 1.50 euro") == {"21€", "39,2€", "1,5€"}
    assert markers_in("-20 % ou 30%") == {"20%", "30%"}


def test_markers_read_numbers_written_in_words():
    assert markers_in("à huit heures douze, arrivée neuf heures quarante-huit") == {"8h12", "9h48"}
    assert markers_in("de sept heures et demie à dix heures") == {"7h30", "10h"}
    assert markers_in("vingt et un euros, soixante-dix-huit euros") == {"21€", "78€"}
    assert markers_in("quatre-vingt-douze euros, cent vingt euros") == {"92€", "120€"}
    assert markers_in("trente-neuf euros vingt, un euro cinquante") == {"39,2€", "1,5€"}
    assert markers_in("trente pour cent de réduction") == {"30%"}


def test_markers_ignore_words_and_bare_numbers():
    assert markers_in("8 personnes, chez Hugo, une table pour quatre ou cinq") == set()


def test_free_text_markers_match_case_insensitively():
    assert contains_marker("La lasagne aux légumes.", "Lasagne")
    assert contains_marker("Il part à 8 h 12.", "8h12")
    assert not contains_marker("Il part à 8 h 15.", "8h12")


def test_paths_resolve_with_wildcards():
    assert resolves(DATA, "trains.*.depart")
    assert resolves(DATA, "trains.0")
    assert not resolves(DATA, "trains.*.arrivee")
    assert not resolves(DATA, "horaires")


def test_a_marker_unlocks_at_the_first_turn_asking_for_a_field_that_holds_it():
    by_marker = {lock.marker: lock for lock in locks(DATA, {"trains.*.depart": 2, "trains": 4})}
    assert by_marker["8h12"].unlocked_at == 2
    assert by_marker["21€"].unlocked_at == 4
    assert by_marker["30%"].unlocked_at is None


# --- word_limit ---


def test_word_limit_passes_short_replies():
    lines = [c("Bonjour.", 1), e("Bonjour. Comment vous appelez-vous ?", 1)]
    assert checks.word_limit(lines).passed


def test_word_limit_allows_exactly_the_limit_and_fails_one_over():
    at_limit = " ".join(["mot"] * 40)
    assert checks.word_limit([e(at_limit, 1)]).passed
    assert not checks.word_limit([e(at_limit + " mot", 1)]).passed


def test_word_limit_fails_on_the_raw_model_text_even_if_the_adapter_cut_it():
    long = " ".join(["mot"] * 41)
    result = checks.word_limit([e(" ".join(["mot"] * 40), 1, raw=long)])
    assert not result.passed
    assert "41 words" in result.failures[0]


# --- examiner_only_data ---


def test_data_given_after_it_is_asked_passes():
    lines = [
        c("Bonjour, je veux aller à Grenoble.", 1),
        e("Bonjour. Pour quel jour ?", 1),
        c("Il y a quels trains le matin ?", 2),
        e("Il y a un train à 8 h 12 et un train à 10 h 35.", 2),
        c("Le premier coûte combien ?", 3),
        e("Il coûte 21 euros.", 3),
    ]
    result = checks.examiner_only_data(lines, DATA, {"trains.*.depart": 2, "trains.0.prix": 3})
    assert result.passed, result.failures


def test_data_given_before_it_is_asked_fails():
    lines = [
        c("Il y a quels trains le matin ?", 1),
        e("Il y a un train à 8h12, il coûte 21 euros.", 1),
    ]
    result = checks.examiner_only_data(lines, DATA, {"trains.*.depart": 1, "trains.0.prix": 3})
    assert not result.passed
    assert "'21€'" in result.failures[0] and "turn 3" in result.failures[0]


def test_data_spelled_out_in_words_is_caught():
    lines = [c("Il y a quels trains le matin ?", 1), e("Il part à huit heures douze.", 1)]
    assert checks.examiner_only_data(lines, DATA, {"trains.*.depart": 1}).passed
    lines = [c("Bonjour.", 1), e("Le premier part à huit heures douze.", 1)]
    result = checks.examiner_only_data(lines, DATA, {"trains.*.depart": 2})
    assert not result.passed
    assert "'8h12'" in result.failures[0]


def test_data_never_asked_fails():
    lines = [c("Merci.", 1), e("Avec la carte, vous avez 30 % de réduction.", 1)]
    result = checks.examiner_only_data(lines, DATA, {})
    assert not result.passed
    assert "never asked" in result.failures[0]


def test_free_text_markers_count_too():
    lines = [c("Merci.", 1), e("Vous pouvez payer en espèces.", 1)]
    result = checks.examiner_only_data(lines, DATA, {}, {"paiement": ["espèces"]})
    assert not result.passed


def test_a_value_the_candidate_said_first_is_not_a_leak():
    lines = [c("Je voudrais le train de 10h35.", 1), e("D'accord, le train de 10 h 35.", 1)]
    assert checks.examiner_only_data(lines, DATA, {}).passed


def test_a_value_in_the_candidate_brief_is_not_a_leak():
    lines = [c("Bonjour.", 1), e("Bonjour, le train de 8h12, c'est ça ?", 1)]
    assert checks.examiner_only_data(lines, DATA, {}, public_text="Votre train part à 8h12.").passed


def test_items_without_data_are_skipped():
    result = checks.examiner_only_data([e("Bonjour.", 0)], None, {})
    assert result.passed and result.skipped


# --- french_and_vous ---


def test_french_with_vous_passes():
    lines = [e("D'accord. Et vous, qu'est-ce que vous faites le week-end ?", 1)]
    assert checks.french_and_vous(lines).passed


def test_tu_fails():
    for text in ["Et toi, tu aimes le sport ?", "Je t'écoute.", "Parle-moi de ta famille."]:
        result = checks.french_and_vous([e(text, 1)])
        assert not result.passed, text
        assert "tu" in result.failures[0]


def test_english_fails():
    result = checks.french_and_vous([e("Sorry, can you say that again please?", 1)])
    assert not result.passed
    assert "English" in result.failures[0]


def test_one_english_word_is_enough_to_fail():
    result = checks.french_and_vous([e("Sorry, je ne peux pas vous aider.", 1)])
    assert not result.passed
    assert "English" in result.failures[0]


def test_a_borrowed_word_is_not_english():
    assert checks.french_and_vous([e("Vous aimez le football ou le week-end ?", 1)]).passed
