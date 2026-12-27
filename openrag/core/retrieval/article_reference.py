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

# "L. 421-1", "L421-1", "l 421-13-1", "R.* 133-1", "R*133-1", "LO. 111-1", "A. 123-4".
# A bare number ("article 5") is left out: it does not say which kind of article it is.
_ARTICLE = re.compile(
    r"""(?<![\w.-])
        (?P<prefix>LO|[LRDA])
        \s?\.?\s?(?P<star>\*)?\s?\.?\s?
        (?P<number>\d{1,5}(?:-\d{1,4})*)
        (?![\w]|-\d)
        (?:\ (?P<suffix>[A-Z])(?![\w'’]))?""",
    re.IGNORECASE | re.VERBOSE,
)
_HYPHENS = re.compile("[\u2010\u2011\u2012\u2013\u2212]")


def extract_article_numbers(text: str) -> list[str]:
    """The article numbers quoted in *text*, compact (``L421-1``), in order, each once."""
    numbers: dict[str, None] = {}
    for match in _ARTICLE.finditer(_HYPHENS.sub("-", (text or "").replace("\u00a0", " "))):
        prefix = match["prefix"]
        if prefix == "a":
            # "il y a 10 ans": only the capital letter designates an article.
            continue
        number = f"{prefix.upper()}{match['star'] or ''}{match['number']}"
        suffix = match["suffix"]
        if suffix and suffix.isupper():
            # "R. 421-21 A" is an article of its own, but "L. 421-1 A quelles
            # conditions…" starts a sentence: look both up, the longer one first.
            numbers[f"{number} {suffix}"] = None
        numbers[number] = None
    return list(numbers)[:MAX_ARTICLES]


def article_number_variants(number: str) -> list[str]:
    """*number* as files may hold it: people leave out the ``*`` of ``R*133-1``."""
    if "*" in number:
        return [number]
    digits = number.lstrip("LODRA")
    return [number, f"{number[: -len(digits)]}*{digits}"]


def _part(chunk: Chunk) -> tuple[int, int]:
    def as_int(value) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    return as_int(chunk.metadata.get("part")), as_int(chunk.metadata.get("chunk_index"))


def order_article_chunks(numbers: list[str], chunks: list[Chunk]) -> list[Chunk]:
    """*chunks* in the order the question quotes their articles, each article in reading order."""
    rank = {variant: index for index, number in enumerate(numbers) for variant in article_number_variants(number)}
    known = [chunk for chunk in chunks if chunk.metadata.get(ARTICLE_METADATA_KEY) in rank]
    # The file id keeps the parts of same-numbered articles of two codes apart.
    known.sort(
        key=lambda c: (
            rank[c.metadata[ARTICLE_METADATA_KEY]],
            c.partition,
            str(c.metadata.get("legiarti") or ""),
            _part(c),
        )
    )
    # An equal share each, so a long first article does not push out the second one quoted.
    share = max(1, MAX_ARTICLE_CHUNKS // max(1, len({rank[c.metadata[ARTICLE_METADATA_KEY]] for c in known})))
    taken: dict[int, int] = {}
    kept = []
    for chunk in known:
        article = rank[chunk.metadata[ARTICLE_METADATA_KEY]]
        taken[article] = taken.get(article, 0) + 1
        if taken[article] <= share:
            kept.append(chunk)
    return kept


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
