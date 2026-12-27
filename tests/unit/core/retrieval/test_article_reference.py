"""Article numbers quoted in a question, and where their chunks end up in the results."""

from __future__ import annotations

import pytest
from core.models.chunk import Chunk
from core.models.query import Query, TemporalPredicate
from core.models.retrieval_result import ScoredChunk
from core.retrieval.article_reference import (
    MAX_ARTICLE_CHUNKS,
    article_number_variants,
    extract_article_numbers,
    order_article_chunks,
    put_first,
)
from core.retrieval.pipeline import RetrieverPipeline
from core.retrieval.retriever import Retriever


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Que dit l'article L. 421-1 ?", ["L421-1"]),
        ("article L421-1 du CESEDA", ["L421-1"]),
        ("article l.421-13-1", ["L421-13-1"]),
        ("l'article L.\u00a0421\u20111", ["L421-1"]),
        ("R.* 133-1 et R*133-15", ["R*133-1", "R*133-15"]),
        ("les articles L. 434-1, L. 434-2 et L. 434-1", ["L434-1", "L434-2"]),
        ("(D. 231-3).", ["D231-3"]),
        ("A. 123-4", ["A123-4"]),
        ("article R. 421-21 A du CESEDA", ["R421-21 A", "R421-21"]),
        ("l'article L. 421-1 a changé", ["L421-1"]),
        # Not article numbers.
        ("il y a 10-12 ans", []),
        ("Quel est le délai de 90 jours ?", []),
        ("l'article 5 de la loi n° 78-17", []),
        ("référence XL421-1 ou L421-1bis", []),
        ("", []),
    ],
)
def test_extract_article_numbers(text, expected):
    assert extract_article_numbers(text) == expected


def test_a_number_without_its_star_also_designates_the_starred_article():
    assert article_number_variants("R133-1") == ["R133-1", "R*133-1"]
    assert article_number_variants("R*133-1") == ["R*133-1"]


def _article(cid: str, number: str, part: int = 1, partition: str = "p") -> Chunk:
    return Chunk(id=cid, text=cid, partition=partition, metadata={"article_num": number, "part": part})


def test_articles_follow_the_question_and_their_parts_the_reading_order():
    chunks = [_article("b", "L2-1"), _article("a2", "R*1-1", 2), _article("a1", "R*1-1", 1), _article("x", "L9-9")]
    assert [c.id for c in order_article_chunks(["R1-1", "L2-1"], chunks)] == ["a1", "a2", "b"]


def test_a_long_first_article_leaves_room_for_the_second():
    long_article = [_article(f"a{n}", "L1-1", n) for n in range(1, 30)]
    kept = order_article_chunks(["L1-1", "L2-1"], [*long_article, _article("b", "L2-1")])
    assert [c.id for c in kept] == ["a1", "a2", "a3", "a4", "b"]
    assert len(order_article_chunks(["L1-1"], long_article)) == MAX_ARTICLE_CHUNKS


def test_put_first_keeps_the_scored_twin():
    scored = ScoredChunk.from_chunk(_article("a", "L1-1"), rerank_score=0.3)
    out = put_first([_article("z", "L9-9"), scored], [_article("a", "L1-1")])
    assert [c.id for c in out] == ["a", "z"]
    assert out[0] is scored


class FakeSearcher:
    def __init__(self) -> None:
        self.search_calls: list[dict] = []
        self.article_calls: list[dict] = []
        self.search_result: list[Chunk] = []
        self.article_result: list[Chunk] = []
        self.article_error: Exception | None = None

    async def search(self, **kwargs):
        self.search_calls.append(kwargs)
        return list(self.search_result)

    async def get_article_chunks(self, **kwargs):
        self.article_calls.append(kwargs)
        if self.article_error is not None:
            raise self.article_error
        return list(self.article_result)


class DroppingReranker:
    """Keeps the first two candidates: the worst case for a quoted article."""

    async def rerank(self, query, documents, top_k=None):
        return [(i, 0.5) for i in range(len(documents))][:2]


def _pipeline(searcher, *, lookup=True, reranker=None) -> RetrieverPipeline:
    return RetrieverPipeline(retriever=Retriever(searcher, article_lookup=lookup), reranker=reranker)


@pytest.fixture
def searcher() -> FakeSearcher:
    s = FakeSearcher()
    s.search_result = [_article("n1", "L420-1"), _article("n2", "L421-8"), _article("n3", "L421-3")]
    s.article_result = [_article("hit", "L421-1")]
    return s


async def test_a_quoted_article_comes_first_even_when_the_reranker_drops_it(searcher):
    out = await _pipeline(searcher, reranker=DroppingReranker()).retrieve_docs(
        partition=["p"], query=Query(query="Que dit l'article L. 421-1 ?"), top_k=2
    )
    assert [c.id for c in out] == ["hit", "n1"]


async def test_a_quoted_article_is_returned_when_the_search_finds_nothing(searcher):
    searcher.search_result = []
    out = await _pipeline(searcher).retrieve_docs(partition=["p"], query=Query(query="L. 421-1"))
    assert [c.id for c in out] == ["hit"]


async def test_the_lookup_keeps_the_scope_of_the_search(searcher):
    query = Query(
        query="L. 421-1", temporal_filters=[TemporalPredicate(operator=">=", value="2026-01-01T00:00:00+00:00")]
    )
    await _pipeline(searcher).retrieve_docs(partition=["p"], query=query, filter_params={"file_id": ["f"]})
    (call,) = searcher.article_calls
    assert call["partition"] == ["p"]
    assert call["filter_params"] == {"file_id": ["f"]}
    assert call["filter"] == searcher.search_calls[0]["filter"] and "created_at" in call["filter"]


async def test_questions_without_a_number_and_disabled_lookups_query_nothing(searcher):
    out = await _pipeline(searcher).retrieve_docs(partition=["p"], query=Query(query="Quel titre de séjour ?"))
    assert [c.id for c in out] == ["n1", "n2", "n3"]
    await _pipeline(searcher, lookup=False).retrieve_docs(partition=["p"], query=Query(query="L. 421-1"))
    assert searcher.article_calls == []


async def test_a_number_no_file_carries_or_a_failed_lookup_changes_nothing(searcher):
    searcher.article_result = []
    pipeline = _pipeline(searcher)
    assert [c.id for c in await pipeline.retrieve_docs(["p"], Query(query="L. 421-1"))] == ["n1", "n2", "n3"]
    searcher.article_error = RuntimeError("milvus")
    assert [c.id for c in await pipeline.retrieve_docs(["p"], Query(query="L. 421-1"))] == ["n1", "n2", "n3"]
