"""Article numbers quoted in a question, and where their chunks end up in the results."""

from __future__ import annotations

import pytest
from core.models.chunk import Chunk
from core.models.query import Query, SearchQueries, TemporalPredicate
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
        ("l'article L. 421-1 a changé", ["L421-1", "L421-1 A"]),
        ("l'article R. 421-21A", ["R421-21 A", "R421-21"]),
        ("article r421-21a ?", ["R421-21 A", "R421-21"]),
        ("R. 421-21\u202fA", ["R421-21 A", "R421-21"]),
        ("L'article R. 421-21 A-t-il changé ?", ["R421-21"]),
        ("l'article L. 421 - 1 ?", ["L421-1"]),
        ("L421\u20141", ["L421-1"]),
        ("art.L. 421-1", ["L421-1"]),
        ("l'article a. 123-4", ["A123-4"]),
        # Lettered articles count once each towards the limit.
        ("R. 1-1 A, R. 2-1 A, R. 3-1 A et R. 4-1 A", [f"R{n}-1{s}" for n in range(1, 5) for s in (" A", "")]),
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
    assert article_number_variants("R*133-1") == ["R*133-1", "R133-1"]


def _article(cid: str, number: str, part: int = 1, partition: str = "p") -> Chunk:
    return Chunk(id=cid, text=cid, partition=partition, metadata={"article_num": number, "part": part})


def test_articles_follow_the_question_and_their_parts_the_reading_order():
    chunks = [_article("b", "L2-1"), _article("a2", "R*1-1", 2), _article("a1", "R*1-1", 1), _article("x", "L9-9")]
    assert [c.id for c in order_article_chunks(["R1-1", "L2-1"], chunks)] == ["a1", "a2", "b"]


def test_a_long_first_article_leaves_room_for_the_second():
    long_article = [_article(f"a{n}", "L1-1", n) for n in range(1, 30)]
    kept = order_article_chunks(["L1-1", "L2-1"], [*long_article, _article("b", "L2-1")])
    assert [c.id for c in kept] == ["a1", "a2", "a3", "a4", "a5", "a6", "a7", "b"]
    assert [c.id for c in order_article_chunks(["L1-1", "L2-1"], [*long_article, _article("b", "L2-1")], limit=2)] == [
        "a1",
        "b",
    ]
    assert len(order_article_chunks(["L1-1"], long_article)) == MAX_ARTICLE_CHUNKS


def test_the_same_number_in_two_codes_keeps_both():
    code_a = [_article(f"a{n}", "L1-1", n, partition="a") for n in range(1, 12)]
    kept = order_article_chunks(["L1-1"], [*code_a, _article("b", "L1-1", partition="b")])
    assert [c.id for c in kept][-1] == "b" and len(kept) == MAX_ARTICLE_CHUNKS


def test_quoting_an_article_twice_keeps_its_first_place():
    chunks = [_article("b", "L421-2"), _article("a", "R*133-1")]
    assert [c.id for c in order_article_chunks(["R133-1", "L421-2", "R*133-1"], chunks)] == ["a", "b"]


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
        return [c for c in self.article_result if c.metadata["article_num"] in kwargs["article_numbers"]]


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


async def test_quoted_articles_stay_first_once_the_sub_queries_are_fused(searcher):
    # Both sub-queries find the same neighbours, which RRF then ranks above either article.
    searcher.article_result = [_article("one", "L423-1"), _article("two", "L423-3")]
    queries = SearchQueries(query_list=[Query(query="Article L. 423-1"), Query(query="Article L. 423-3")])
    out = await _pipeline(searcher).get_relevant_docs(partition=["p"], search_queries=queries, top_k=3)
    assert [c.id for c in out] == ["one", "two", "n1"]


async def test_one_failed_lookup_does_not_lose_the_other_article(searcher):
    lookup = searcher.get_article_chunks

    async def failing_once(**kwargs):
        if "L1-1" in kwargs["article_numbers"]:
            raise RuntimeError("milvus")
        return await lookup(**kwargs)

    searcher.get_article_chunks = failing_once
    out = await _pipeline(searcher).retrieve_docs(partition=["p"], query=Query(query="L. 1-1 et L. 421-1"))
    assert out[0].id == "hit"
