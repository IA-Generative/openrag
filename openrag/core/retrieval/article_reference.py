"""Legal article numbers quoted in a question, and the chunks they designate.

A question such as "Que dit l'article L. 421-1 ?" names its answer exactly, yet
similarity search handles it poorly: BM25 splits the number into "l", "421"
and "1", neighbouring articles embed almost identically, and the longer the
article the less its number weighs for the reranker. When files carry an
``article_num`` metadata (``L421-1``, ``R*133-1``), the retrieval looks the
number up there and puts the match first.

A number no file carries changes nothing, so a false detection costs one
metadata query and never a result.
"""

from __future__ import annotations

import re

from core.models.chunk import Chunk

#: File metadata holding the article number, in its compact form.
ARTICLE_METADATA_KEY = "article_num"

#: Articles looked up for one query. Past it, the question is a list rather than a quotation.
MAX_ARTICLES = 5
#: Chunks put first for one query, so quoted articles never fill the whole context.
MAX_ARTICLE_CHUNKS = 8

# "L. 421-1", "L421-1", "l 421 - 13-1", "R.* 133-1", "R*133-1", "LO. 111-1", "A. 123-4", "R421-21A".
# A bare number ("article 5") is left out: it does not say which kind of article it is.
_ARTICLE = re.compile(
    r"""(?<![\w-])
        (?P<prefix>LO|[LRDA])
        \s?(?P<dot>\.)?\s?(?P<star>\*)?\s?\.?\s?
        (?P<number>\d{1,5}(?:\s?-\s?\d{1,4})*)
        (?!\d|\s?-\s?\d)
        (?:(?P<gap>\s*)(?P<suffix>[A-Z])(?![\w'’-]))?
        (?!\w)""",
    re.IGNORECASE | re.VERBOSE,
)
_HYPHENS = re.compile("[\u2010-\u2015\u2212]")


def _cited_numbers(text: str) -> list[list[str]]:
    """One entry per article quoted in *text*: the numbers it may be stored under, likeliest first."""
    cited: dict[str, list[str]] = {}
    for match in _ARTICLE.finditer(_HYPHENS.sub("-", text or "")):
        prefix = match["prefix"]
        if prefix == "a" and not match["dot"]:
            # "il y a 10 ans": without its dot, only the capital letter designates an article.
            continue
        number = f"{prefix.upper()}{match['star'] or ''}{re.sub(r'\s', '', match['number'])}"
        readings = [number]
        if suffix := match["suffix"]:
            # "R. 421-21 A" is an article of its own, but "L. 421-1 A quelles
            # conditions…" starts a sentence and "L. 421-1 a changé" goes on:
            # both are looked up. The letter wins when it is glued or a capital.
            lettered = f"{number} {suffix.upper()}"
            readings = [lettered, number] if suffix.isupper() or not match["gap"] else [number, lettered]
        cited.setdefault(readings[0], readings)
    return list(cited.values())[:MAX_ARTICLES]


def extract_article_numbers(text: str) -> list[str]:
    """The article numbers quoted in *text*, compact (``L421-1``), in order, each once."""
    return list(dict.fromkeys(number for readings in _cited_numbers(text) for number in readings))


def article_number_variants(number: str) -> list[str]:
    """*number* as files may hold it, with or without the ``*`` of ``R*133-1``."""
    if "*" in number:
        return [number, number.replace("*", "")]
    digits = number.lstrip("LODRA")
    return [number, f"{number[: -len(digits)]}*{digits}"]


def _part(chunk: Chunk) -> tuple[int, int]:
    def as_int(value) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    return as_int(chunk.metadata.get("part")), as_int(chunk.metadata.get("chunk_index"))


def order_article_chunks(numbers: list[str], chunks: list[Chunk], limit: int = MAX_ARTICLE_CHUNKS) -> list[Chunk]:
    """The *limit* first *chunks*, in the order the question quotes their articles, each in reading order."""
    rank: dict[str, int] = {}
    for index, number in enumerate(numbers):
        for variant in article_number_variants(number):
            rank.setdefault(variant, index)

    # Two codes can hold the same number: ``legiarti``, which the parts of one
    # article share, keeps their articles apart.
    articles: dict[tuple[int, str, str], list[Chunk]] = {}
    for chunk in chunks:
        number = chunk.metadata.get(ARTICLE_METADATA_KEY)
        if number in rank:
            key = (rank[number], chunk.partition, str(chunk.metadata.get("legiarti") or ""))
            articles.setdefault(key, []).append(chunk)

    # One part of each article in turn, so a long one does not push out the others.
    parts = {key: sorted(found, key=_part) for key, found in sorted(articles.items())}
    shares = dict.fromkeys(parts, 0)
    room = min(limit, MAX_ARTICLE_CHUNKS)
    while room > 0 and any(shares[key] < len(found) for key, found in parts.items()):
        for key, found in parts.items():
            if room > 0 and shares[key] < len(found):
                shares[key] += 1
                room -= 1
    return [chunk for key, found in parts.items() for chunk in found[: shares[key]]]


def add_missing(chunks: list[Chunk], articles: list[Chunk]) -> list[Chunk]:
    """*chunks* followed by the *articles* they lack."""
    present = {chunk.id for chunk in chunks}
    return [*chunks, *(article for article in articles if article.id not in present)]


def put_first(chunks: list[Chunk], articles: list[Chunk]) -> list[Chunk]:
    """*articles* then the rest of *chunks*. A chunk of *chunks* is kept over its twin: it may carry a score."""
    if not articles:
        return chunks
    ranked = {chunk.id: chunk for chunk in chunks}
    first = [ranked.get(article.id, article) for article in articles]
    ids = {chunk.id for chunk in first}
    return [*first, *(chunk for chunk in chunks if chunk.id not in ids)]


__all__ = [
    "ARTICLE_METADATA_KEY",
    "MAX_ARTICLES",
    "MAX_ARTICLE_CHUNKS",
    "add_missing",
    "article_number_variants",
    "extract_article_numbers",
    "order_article_chunks",
    "put_first",
]
