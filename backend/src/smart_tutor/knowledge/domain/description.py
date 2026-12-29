"""What the first-pages step learns about a content, and its work key (PRD §9.2 steps 4 and 6, §9.9, D22).

The fields come from a model reading untrusted page text (the describer's schema has checked their types), so every
one is checked here and any bad field rejects the whole description, except the optional `doi` and `year`: an invalid
one becomes None and the rest is kept. Error messages name the field, never its value.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from smart_tutor.knowledge.domain.errors import InvalidDescriptionError

MAX_TITLE = 500
MAX_AUTHORS = 50
MAX_AUTHOR = 200
MAX_SUMMARY = 1000
MAX_SUBJECT_NAME = 60
PROPOSED_SUBJECTS = 3
MIN_YEAR, MAX_YEAR = 1000, 2100
_DOI = re.compile(r"10\.\d{4,9}/\S+")
_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_CONTROL = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]")


@dataclass(frozen=True)
class DocumentDescription:
    title: str
    authors: tuple[str, ...]
    year: int | None
    doi: str | None  # normalized: lowercase, no prefix
    summary: str
    proposed_subject_names: tuple[str, ...]

    @property
    def work_key(self) -> str:
        return work_key(self.doi, self.title, self.year)


def parse_description(
    *,
    title: str,
    authors: Sequence[str],
    year: int | None,
    doi: str | None,
    summary: str,
    proposed_subject_names: Sequence[str],
) -> DocumentDescription:
    """The checked and cleaned fields of a describe_document call; raises InvalidDescriptionError on any bad one."""
    title = _text(title, "title", MAX_TITLE)
    if not normalize_title(title):
        raise InvalidDescriptionError("title has no letters or digits")
    if len(authors) > MAX_AUTHORS:
        raise InvalidDescriptionError(f"authors has more than {MAX_AUTHORS} names")
    names = tuple(_text(name, "proposed_subject_names", MAX_SUBJECT_NAME) for name in proposed_subject_names)
    if len(names) != PROPOSED_SUBJECTS or len({n.casefold() for n in names}) != PROPOSED_SUBJECTS:
        raise InvalidDescriptionError(f"proposed_subject_names needs {PROPOSED_SUBJECTS} distinct names")
    return DocumentDescription(
        title=title,
        authors=tuple(_text(author, "authors", MAX_AUTHOR) for author in authors),
        year=year if year is not None and MIN_YEAR <= year <= MAX_YEAR else None,
        doi=_doi_or_none(doi),
        summary=_text(summary, "summary", MAX_SUMMARY),
        proposed_subject_names=names,
    )


def normalize_doi(raw: str) -> str:
    """Lowercase, without a doi.org or `doi:` prefix or trailing punctuation; raises InvalidDescriptionError unless
    it matches 10.xxxx/yyy."""
    doi = _DOI_PREFIX.sub("", raw.strip()).lower().rstrip(".,;)")
    if not _DOI.fullmatch(doi):
        raise InvalidDescriptionError("doi isn't a DOI")
    return doi


def normalize_title(title: str) -> str:
    """NFKC, case-folded, letters and digits only, single spaces: equal for one title typed differently."""
    folded = unicodedata.normalize("NFKC", title).casefold()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in folded).split())


def work_key(doi: str | None, title: str, year: int | None) -> str:
    """Which work a content is (PRD glossary "Work"): the DOI, else the normalized title and year."""
    if doi:
        return f"doi:{normalize_doi(doi)}"
    return f"title:{normalize_title(title)}:{'' if year is None else year}"


def _text(value: str, field: str, limit: int) -> str:
    cleaned = " ".join(_CONTROL.sub(" ", value).split())
    if not cleaned or len(cleaned) > limit:
        raise InvalidDescriptionError(f"{field} must be 1 to {limit} characters")
    return cleaned


def _doi_or_none(value: str | None) -> str | None:
    """The normalized DOI, or None when it is absent or isn't a DOI."""
    if value is None:
        return None
    try:
        return normalize_doi(value)
    except InvalidDescriptionError:
        return None
