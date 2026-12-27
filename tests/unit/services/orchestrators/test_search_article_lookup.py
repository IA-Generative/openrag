"""``GET /search`` puts the articles a question quotes first, within ``top_k``."""

from __future__ import annotations

from types import SimpleNamespace

from core.config.retrieval import RetrieverConfig
from core.models.chunk import Chunk
from di.retrieval import create_retrieval_service


class ArticleSearcher:
    def __init__(self):
        self.article_calls: list[dict] = []

    async def search(self, **kwargs):
        return [Chunk(id=str(n), text="t", partition="p") for n in range(3)]

    async def get_article_chunks(self, **kwargs):
        self.article_calls.append(kwargs)
        return [Chunk(id="hit", text="t", partition="p", metadata={"article_num": "L421-1"})]


class KeepOrderReranker:
    async def rerank(self, *, query, documents, top_k):
        return [(index, 1.0) for index in range(len(documents))]


async def _search(searcher, *, lookup=True, rerank=False, text="article L. 421-1", **kwargs):
    config = SimpleNamespace(
        retriever=RetrieverConfig(article_lookup=lookup),
        reranker=SimpleNamespace(enabled=rerank, top_k=5),
        partitions={},
        models=SimpleNamespace(reranker={}),
    )
    service = create_retrieval_service(searcher=searcher, reranker=KeepOrderReranker(), config=config)
    chunks = await service.search(
        text=text, partitions=["p"], top_k=3, similarity_threshold=0.2, rerank=rerank, **kwargs
    )
    return [chunk.id for chunk in chunks]


async def test_the_quoted_article_takes_the_place_of_the_last_result():
    assert await _search(ArticleSearcher()) == ["hit", "0", "1"]


async def test_also_with_the_reranker():
    assert await _search(ArticleSearcher(), rerank=True) == ["hit", "0", "1"]


async def test_the_lookup_is_scoped_like_the_search():
    searcher = ArticleSearcher()
    await _search(searcher, filter="lang == 'fr'", filter_params={"file_id": ["f"]})
    (call,) = searcher.article_calls
    assert (call["partition"], call["filter"], call["filter_params"]) == (["p"], "lang == 'fr'", {"file_id": ["f"]})


async def test_nothing_changes_without_a_number_or_when_switched_off():
    searcher = ArticleSearcher()
    assert await _search(searcher, text="titre de séjour") == ["0", "1", "2"]
    assert await _search(searcher, lookup=False) == ["0", "1", "2"]
    assert searcher.article_calls == []


def test_the_lookup_is_on_by_default():
    assert RetrieverConfig().article_lookup is True
