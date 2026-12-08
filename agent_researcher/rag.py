"""Local, provider-independent retrieval and durable knowledge storage."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import threading
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol, Sequence


def _terms(text: str) -> list[str]:
    return re.findall(r"[\w]+", text.casefold(), flags=re.UNICODE)


@dataclass(frozen=True)
class KnowledgeDocument:
    text: str
    source: str = "manual"
    metadata: Mapping[str, Any] = field(default_factory=dict)
    document_id: str | None = None


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: str
    chunk_index: int
    text: str
    source: str
    metadata: dict[str, Any]
    score: float
    vector_score: float = 0.0
    lexical_score: float = 0.0
    rerank_score: float = 0.0


class TextChunker:
    """Split text into overlapping word windows while preserving word order."""

    def __init__(self, chunk_size: int = 180, overlap: int = 30):
        if (
            not isinstance(chunk_size, int)
            or isinstance(chunk_size, bool)
            or not isinstance(overlap, int)
            or isinstance(overlap, bool)
            or chunk_size < 1
            or overlap < 0
            or overlap >= chunk_size
        ):
            raise ValueError("chunk_size must be positive and overlap smaller than chunk_size")
        self.chunk_size = chunk_size
        self.overlap = overlap

    def split(self, text: str) -> list[str]:
        words = text.split()
        if not words:
            return []
        step = self.chunk_size - self.overlap
        return [
            " ".join(words[start : start + self.chunk_size])
            for start in range(0, len(words), step)
        ]


class EmbeddingModel(Protocol):
    def embed(self, text: str) -> Sequence[float]: ...


class HashingEmbeddingModel:
    """Deterministic offline feature vectors; inject a semantic model for production."""

    def __init__(self, dimensions: int = 384):
        if not isinstance(dimensions, int) or isinstance(dimensions, bool) or dimensions < 16:
            raise ValueError("dimensions must be at least 16")
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        words = _terms(text)
        features = words + [f"{left}_{right}" for left, right in zip(words, words[1:])]
        vector = [0.0] * self.dimensions
        for feature in features:
            digest = hashlib.sha256(feature.encode("utf-8")).digest()
            index = int.from_bytes(digest[:8], "big") % self.dimensions
            vector[index] += 1.0 if digest[8] & 1 else -1.0
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


class CallableEmbeddingModel:
    """Adapt a provider's text-to-vector callable to the embedding interface."""

    def __init__(self, embed: Callable[[str], Sequence[float]]):
        self._embed = embed

    def embed(self, text: str) -> Sequence[float]:
        return self._embed(text)


@dataclass(frozen=True)
class _StoredChunk:
    document_id: str
    chunk_index: int
    text: str
    source: str
    metadata: dict[str, Any]
    embedding: list[float]


class KnowledgeMemory:
    """SQLite-backed memory shared across runs, optionally isolated by namespace."""

    def __init__(
        self,
        database: str | Path = ":memory:",
        *,
        chunker: TextChunker | None = None,
        embedding_model: EmbeddingModel | None = None,
    ):
        self.database = str(database)
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.chunker = chunker or TextChunker()
        self.embedding_model = embedding_model or HashingEmbeddingModel()
        self._connection = sqlite3.connect(self.database, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._initialize()

    def _initialize(self) -> None:
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS knowledge_documents (
                    namespace TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    metadata TEXT NOT NULL,
                    PRIMARY KEY (namespace, document_id)
                );
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    namespace TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    embedding TEXT NOT NULL,
                    PRIMARY KEY (namespace, document_id, chunk_index),
                    FOREIGN KEY (namespace, document_id)
                        REFERENCES knowledge_documents(namespace, document_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS knowledge_chunks_namespace
                    ON knowledge_chunks(namespace);
                """
            )

    def add_document(
        self,
        document: KnowledgeDocument,
        *,
        namespace: str = "default",
    ) -> str:
        namespace = self._validate_namespace(namespace)
        text = document.text.strip()
        if not text:
            raise ValueError("document text must not be blank")
        source = document.source.strip()
        if not source:
            raise ValueError("document source must not be blank")
        metadata = json.dumps(dict(document.metadata), ensure_ascii=False, sort_keys=True)
        document_id = document.document_id or hashlib.sha256(
            f"{namespace}\0{source}\0{text}".encode("utf-8")
        ).hexdigest()
        chunks = self.chunker.split(text)
        vectors = [self._validated_embedding(chunk) for chunk in chunks]

        with self._lock, self._connection:
            self._connection.execute(
                """INSERT INTO knowledge_documents(namespace, document_id, source, metadata)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(namespace, document_id) DO UPDATE SET
                       source=excluded.source, metadata=excluded.metadata""",
                (namespace, document_id, source, metadata),
            )
            self._connection.execute(
                "DELETE FROM knowledge_chunks WHERE namespace=? AND document_id=?",
                (namespace, document_id),
            )
            self._connection.executemany(
                """INSERT INTO knowledge_chunks
                   (namespace, document_id, chunk_index, content, embedding)
                   VALUES (?, ?, ?, ?, ?)""",
                [
                    (namespace, document_id, index, chunk, json.dumps(vector))
                    for index, (chunk, vector) in enumerate(zip(chunks, vectors))
                ],
            )
        return document_id

    def delete_document(self, document_id: str, *, namespace: str = "default") -> bool:
        namespace = self._validate_namespace(namespace)
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM knowledge_documents WHERE namespace=? AND document_id=?",
                (namespace, document_id),
            )
        return cursor.rowcount > 0

    def vector_search(
        self,
        query: str,
        *,
        top_k: int = 5,
        namespace: str = "default",
        metadata_filter: Mapping[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        namespace = self._validate_namespace(namespace)
        self._validate_top_k(top_k)
        if not query.strip() or top_k == 0:
            return []
        query_vector = self._validated_embedding(query)
        ranked = []
        for row in self._rows(namespace):
            if not _metadata_matches(row.metadata, metadata_filter):
                continue
            score = _cosine(query_vector, row.embedding)
            if score > 0:
                ranked.append(
                    RetrievedChunk(
                        document_id=row.document_id,
                        chunk_index=row.chunk_index,
                        text=row.text,
                        source=row.source,
                        metadata=row.metadata,
                        score=score,
                        vector_score=score,
                    )
                )
        return sorted(ranked, key=lambda item: (-item.score, item.document_id, item.chunk_index))[:top_k]

    def _rows(self, namespace: str) -> list[_StoredChunk]:
        with self._lock:
            rows = self._connection.execute(
                """SELECT c.document_id, c.chunk_index, c.content, c.embedding,
                          d.source, d.metadata
                   FROM knowledge_chunks AS c
                   JOIN knowledge_documents AS d
                     ON d.namespace=c.namespace AND d.document_id=c.document_id
                   WHERE c.namespace=?""",
                (namespace,),
            ).fetchall()
        return [
            _StoredChunk(
                document_id=row["document_id"],
                chunk_index=row["chunk_index"],
                text=row["content"],
                source=row["source"],
                metadata=json.loads(row["metadata"]),
                embedding=json.loads(row["embedding"]),
            )
            for row in rows
        ]

    def count_documents(self, *, namespace: str = "default") -> int:
        namespace = self._validate_namespace(namespace)
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(*) FROM knowledge_documents WHERE namespace=?", (namespace,)
            ).fetchone()
        return int(row[0])

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _validated_embedding(self, text: str) -> list[float]:
        vector = [float(value) for value in self.embedding_model.embed(text)]
        if not vector or any(not math.isfinite(value) for value in vector):
            raise ValueError("embedding model must return a non-empty finite vector")
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector

    @staticmethod
    def _validate_namespace(namespace: str) -> str:
        if not isinstance(namespace, str) or not namespace.strip():
            raise ValueError("namespace must not be blank")
        return namespace.strip()

    @staticmethod
    def _validate_top_k(top_k: int) -> None:
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 0:
            raise ValueError("top_k must be a non-negative integer")


class RAGPipeline:
    """Document ingestion, chunking, embedding and vector retrieval."""

    def __init__(self, memory: KnowledgeMemory | None = None):
        self.memory = memory or KnowledgeMemory()

    def ingest(
        self,
        documents: Iterable[KnowledgeDocument | Mapping[str, Any]],
        *,
        namespace: str = "default",
    ) -> list[str]:
        identifiers = []
        for document in documents:
            item = document if isinstance(document, KnowledgeDocument) else KnowledgeDocument(**document)
            identifiers.append(self.memory.add_document(item, namespace=namespace))
        return identifiers

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        namespace: str = "default",
        metadata_filter: Mapping[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        return self.memory.vector_search(
            query, top_k=top_k, namespace=namespace, metadata_filter=metadata_filter
        )


class QueryOptimizer:
    """Small deterministic query expansion hook; replaceable by a model later."""

    DEFAULT_SYNONYMS = {
        "ai": ("artificial intelligence",),
        "llm": ("large language model",),
        "rag": ("retrieval augmented generation",),
    }

    def __init__(self, synonyms: Mapping[str, Sequence[str]] | None = None):
        self.synonyms = dict(self.DEFAULT_SYNONYMS if synonyms is None else synonyms)

    def optimize(self, query: str) -> str:
        original = query.strip()
        terms = set(_terms(original))
        additions = []
        for term in sorted(terms):
            for phrase in self.synonyms.get(term, ()):
                if not set(_terms(phrase)).issubset(terms):
                    additions.append(phrase)
                    terms.update(_terms(phrase))
        return " ".join([original, *additions]).strip()


class Reranker(Protocol):
    def rerank(self, query: str, candidates: Sequence[RetrievedChunk]) -> Sequence[RetrievedChunk]: ...


class KeywordReranker:
    """Transparent lexical reranker for local use; inject a cross-encoder as needed."""

    def rerank(self, query: str, candidates: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        query_terms = set(_terms(query))
        ranked = []
        for candidate in candidates:
            content_terms = set(_terms(candidate.text))
            coverage = len(query_terms & content_terms) / max(len(query_terms), 1)
            phrase_match = 0.25 if query.casefold() in candidate.text.casefold() else 0.0
            score = min(1.0, coverage + phrase_match)
            ranked.append(replace(candidate, rerank_score=score))
        return sorted(
            ranked,
            key=lambda item: (-item.rerank_score, -item.score, item.document_id, item.chunk_index),
        )


class AdvancedRAGPipeline(RAGPipeline):
    """Query expansion, BM25/vector hybrid fusion, and a replaceable reranker."""

    def __init__(
        self,
        memory: KnowledgeMemory | None = None,
        *,
        query_optimizer: QueryOptimizer | None = None,
        reranker: Reranker | None = None,
        rrf_k: int = 60,
    ):
        super().__init__(memory)
        if rrf_k < 1:
            raise ValueError("rrf_k must be positive")
        self.query_optimizer = query_optimizer or QueryOptimizer()
        self.reranker = reranker or KeywordReranker()
        self.rrf_k = rrf_k

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        namespace: str = "default",
        metadata_filter: Mapping[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        self.memory._validate_top_k(top_k)
        if not query.strip() or top_k == 0:
            return []
        namespace = self.memory._validate_namespace(namespace)
        optimized_query = self.query_optimizer.optimize(query)
        query_vector = self.memory._validated_embedding(optimized_query)
        rows = [
            row for row in self.memory._rows(namespace)
            if _metadata_matches(row.metadata, metadata_filter)
        ]
        if not rows:
            return []

        vector_scores = {self._key(row): _cosine(query_vector, row.embedding) for row in rows}
        lexical_scores = {
            self._key(row): score
            for row, score in zip(rows, _bm25(optimized_query, [row.text for row in rows]))
        }
        vector_rank = self._rank(rows, vector_scores)
        lexical_rank = self._rank(rows, lexical_scores)
        ranks = [
            {self._key(row): position for position, row in enumerate(ranking, start=1)}
            for ranking in (vector_rank, lexical_rank)
        ]

        fused = []
        for row in rows:
            key = self._key(row)
            score = sum(1 / (self.rrf_k + rank[key]) for rank in ranks if key in rank)
            if score <= 0:
                continue
            fused.append(
                RetrievedChunk(
                    document_id=row.document_id,
                    chunk_index=row.chunk_index,
                    text=row.text,
                    source=row.source,
                    metadata=row.metadata,
                    score=score,
                    vector_score=vector_scores[key],
                    lexical_score=lexical_scores[key],
                )
            )
        candidates = sorted(
            fused, key=lambda item: (-item.score, item.document_id, item.chunk_index)
        )[: max(top_k * 4, top_k)]
        return list(self.reranker.rerank(optimized_query, candidates))[:top_k]

    @staticmethod
    def _key(row: _StoredChunk) -> tuple[str, int]:
        return row.document_id, row.chunk_index

    @classmethod
    def _rank(
        cls, rows: Sequence[_StoredChunk], scores: Mapping[tuple[str, int], float]
    ) -> list[_StoredChunk]:
        return sorted(
            (row for row in rows if scores[cls._key(row)] > 0),
            key=lambda row: (-scores[cls._key(row)], row.document_id, row.chunk_index),
        )


def _metadata_matches(metadata: Mapping[str, Any], required: Mapping[str, Any] | None) -> bool:
    return required is None or all(metadata.get(key) == value for key, value in required.items())


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("stored and query embeddings have different dimensions")
    return sum(a * b for a, b in zip(left, right))


def _bm25(query: str, documents: Sequence[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    document_terms = [Counter(_terms(document)) for document in documents]
    lengths = [sum(counts.values()) for counts in document_terms]
    average_length = sum(lengths) / len(lengths) if lengths else 0.0
    query_terms = set(_terms(query))
    document_frequency = {
        term: sum(term in counts for counts in document_terms) for term in query_terms
    }
    scores = []
    for counts, length in zip(document_terms, lengths):
        score = 0.0
        for term in query_terms:
            frequency = counts[term]
            if not frequency:
                continue
            df = document_frequency[term]
            inverse_frequency = math.log(1 + (len(documents) - df + 0.5) / (df + 0.5))
            normalization = frequency + k1 * (
                1 - b + b * length / average_length if average_length else 1
            )
            score += inverse_frequency * frequency * (k1 + 1) / normalization
        scores.append(score)
    return scores
