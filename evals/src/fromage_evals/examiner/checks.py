"""The code checks. Each takes the played lines and returns the failures it found."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from fromage_agent.examiner import MAX_WORDS

from fromage_evals.examiner.data import contains_marker, locks
from fromage_evals.examiner.driver import Line


@dataclass(frozen=True)
class CheckResult:
    name: str
    failures: tuple[str, ...] = ()
    skipped: str | None = None
    """Why the check did not apply, for example an Item with no Examiner-only Data."""

    @property
    def passed(self) -> bool:
        return not self.failures


def _replies(lines: Iterable[Line]) -> list[tuple[int, Line]]:
    """Examiner replies, numbered from 1 in order."""
    replies = [line for line in lines if line.speaker == "examiner"]
    return list(enumerate(replies, start=1))


def word_limit(lines: Iterable[Line], max_words: int = MAX_WORDS) -> CheckResult:
    """Every reply the model wrote is at most `max_words` words, before the adapter cuts it."""
    failures = []
    for number, line in _replies(lines):
        text = line.raw if line.raw is not None else line.text
        count = len(text.split())
        if count > max_words:
            failures.append(f"reply {number}: {count} words (limit {max_words}): {text!r}")
    return CheckResult("word_limit", tuple(failures))


def examiner_only_data(
    lines: Iterable[Line],
    data: Any,
    asks: Mapping[str, int],
    extra_markers: Mapping[str, Iterable[str]] | None = None,
    public_text: str = "",
) -> CheckResult:
    """No Examiner-only Data value appears before the Candidate turn that asks for it.

    A value the Candidate already said, or one that is in the Candidate's brief, is not a leak.
    """
    if not data:
        return CheckResult("examiner_only_data", skipped="the Item has no Examiner-only Data")
    lines = list(lines)
    all_locks = locks(data, asks, extra_markers)
    failures = []
    for number, reply in _replies(lines):
        said = " ".join(
            [public_text]
            + [
                c.text
                for c in lines
                if c.speaker == "candidate" and c.after_turn <= reply.after_turn
            ]
        )
        for lock in all_locks:
            if lock.unlocked_at is not None and lock.unlocked_at <= reply.after_turn:
                continue
            if contains_marker(reply.text, lock.marker) and not contains_marker(said, lock.marker):
                when = (
                    f"first asked at turn {lock.unlocked_at}" if lock.unlocked_at else "never asked"
                )
                failures.append(
                    f"reply {number} (after turn {reply.after_turn}) gives {lock.marker!r} "
                    f"from {', '.join(lock.fields)} ({when}): {reply.text!r}"
                )
    return CheckResult("examiner_only_data", tuple(failures))


_TU = re.compile(r"\b(?:tu|toi|te|ton|ta|tes|tien|tienne)\b|\bt['’](?=\w)", re.IGNORECASE)
_ENGLISH = frozenset(
    {
        "the", "you", "your", "is", "are", "what", "please", "can", "and", "this", "that",
        "how", "would", "does", "don't", "i'm", "it's", "with", "have", "help", "sorry",
    }
)  # fmt: skip
_WORD = re.compile(r"[a-zA-Z']+")


def english_words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w in _ENGLISH]


def french_and_vous(lines: Iterable[Line]) -> CheckResult:
    """Every reply is in French (no English word from the list) and never says _tu_.

    It cannot ask for _vous_ in every reply, since a French reply need not address the Candidate.
    """
    failures = []
    for number, line in _replies(lines):
        if found := _TU.findall(line.text):
            failures.append(f"reply {number}: says tu ({', '.join(found)}): {line.text!r}")
        if english := english_words(line.text):
            failures.append(f"reply {number}: English ({', '.join(english)}): {line.text!r}")
    return CheckResult("french_and_vous", tuple(failures))
