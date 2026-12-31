"""Phase 4: Persistent ChromaDB vector store management and synchronization."""

import logging
from pathlib import Path
import threading

from .chunking import build_job_chunks
from .config import get_ai_config
from .embeddings import EmbeddingModelError, embed_query, embed_texts

logger = logging.getLogger(__name__)


class VectorStoreError(RuntimeError):
    """Raised when ChromaDB cannot be initialized, updated, or queried."""


_client_lock = threading.Lock()
_clients = {}


def _get_client(persist_dir=None):
    path_str = str(persist_dir or get_ai_config()['chroma_persist_dir'])
    with _client_lock:
        if path_str in _clients:
            return _clients[path_str]
        try:
            # pyrefly: ignore[missing-import]
            import chromadb
        except ImportError as exc:
            raise VectorStoreError(
                'The chromadb package is not installed. Run: pip install chromadb'
            ) from exc

        try:
            Path(path_str).mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=path_str)
        except Exception as exc:
            logger.exception('Failed to initialize ChromaDB at %s', path_str)
            raise VectorStoreError('Unable to initialize the ChromaDB vector database.') from exc

        _clients[path_str] = client
        return client


def get_collection(persist_dir=None, collection_name=None):
    """Get or create the Jobify ChromaDB collection using cosine similarity."""
    cfg = get_ai_config()
    client = _get_client(persist_dir or cfg['chroma_persist_dir'])
    name = collection_name or cfg['chroma_collection']
    try:
        return client.get_or_create_collection(
            name=name,
            metadata={'hnsw:space': 'cosine'},
        )
    except Exception as exc:
        logger.exception('Failed to access ChromaDB collection %s', name)
        raise VectorStoreError(f'Unable to access ChromaDB collection "{name}".') from exc


def reset_client_cache():
    """Clear cached ChromaDB client instances (useful in tests)."""
    with _client_lock:
        for client in list(_clients.values()):
            try:
                if hasattr(client, 'clear_system_cache'):
                    client.clear_system_cache()
            except Exception:
                pass
        _clients.clear()


def delete_job_vectors(job_id, collection=None):
    """Remove all vector chunks associated with a given JobNotification ID."""
    col = collection or get_collection()
    try:
        col.delete(where={'job_id': int(job_id)})
    except Exception as exc:
        logger.exception('Failed to delete vectors for job_id=%s', job_id)
        raise VectorStoreError(f'Failed to remove vectors for job #{job_id}.') from exc


def upsert_job_vectors(job, collection=None):
    """Replace all vector chunks for a single JobNotification record."""
    col = collection or get_collection()
    chunks = build_job_chunks(job)
    # Remove any old chunks first so shrinking descriptions never leave stale vectors
    delete_job_vectors(job.id, collection=col)

    if not chunks:
        return 0

    ids = [chunk['id'] for chunk in chunks]
    texts = [chunk['text'] for chunk in chunks]
    metadatas = [chunk['metadata'] for chunk in chunks]
    embeddings = embed_texts(texts)

    try:
        col.upsert(
            ids=ids,
            documents=texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )
    except Exception as exc:
        logger.exception('Failed to upsert vectors for job_id=%s', job.id)
        raise VectorStoreError(f'Failed to store vectors for job #{job.id}.') from exc

    return len(chunks)


def sync_all_jobs(clear_first=False):
    """Synchronize all JobNotification records from Django DB into ChromaDB."""
    # pyrefly: ignore[missing-import]
    from delivery.models import JobNotification

    cfg = get_ai_config()
    client = _get_client(cfg['chroma_persist_dir'])
    name = cfg['chroma_collection']

    if clear_first:
        try:
            client.delete_collection(name=name)
        except Exception:
            pass

    collection = get_collection(persist_dir=cfg['chroma_persist_dir'], collection_name=name)
    jobs = list(JobNotification.objects.all().order_by('id'))
    active_ids = {int(job.id) for job in jobs}

    # Prune orphaned chunks whose JobNotification no longer exists
    pruned_chunks = 0
    if not clear_first:
        try:
            existing = collection.get(include=['metadatas'])
            orphan_ids = [
                chunk_id
                for chunk_id, meta in zip(existing.get('ids') or [], existing.get('metadatas') or [])
                if not meta or int(meta.get('job_id', -1)) not in active_ids
            ]
            if orphan_ids:
                collection.delete(ids=orphan_ids)
                pruned_chunks = len(orphan_ids)
        except Exception as exc:
            logger.warning('Could not prune orphaned ChromaDB chunks: %s', exc)

    total_chunks = 0
    all_ids = []
    all_texts = []
    all_metadatas = []

    for job in jobs:
        for chunk in build_job_chunks(job):
            all_ids.append(chunk['id'])
            all_texts.append(chunk['text'])
            all_metadatas.append(chunk['metadata'])

    if all_texts:
        all_embeddings = embed_texts(all_texts)
        batch_size = 100
        for start in range(0, len(all_ids), batch_size):
            end = start + batch_size
            try:
                collection.upsert(
                    ids=all_ids[start:end],
                    documents=all_texts[start:end],
                    embeddings=all_embeddings[start:end],
                    metadatas=all_metadatas[start:end],
                )
            except Exception as exc:
                logger.exception('Batch upsert failed for ChromaDB')
                raise VectorStoreError('Failed to write embeddings batch to ChromaDB.') from exc
        total_chunks = len(all_ids)

    return {
        'jobs_indexed': len(jobs),
        'chunks_indexed': total_chunks,
        'chunks_pruned': pruned_chunks,
    }


def search_similar_jobs(query, top_k=None, where=None):
    """Search ChromaDB for the most relevant job chunks matching the query."""
    cfg = get_ai_config()
    k = cfg['top_k'] if top_k is None else max(1, int(top_k))
    collection = get_collection()

    try:
        total = collection.count()
    except Exception as exc:
        logger.exception('Failed to count ChromaDB records')
        raise VectorStoreError('ChromaDB collection is unavailable.') from exc

    if total == 0:
        return []

    n_results = min(k, total)
    query_embedding = embed_query(query)

    kwargs = {
        'query_embeddings': [query_embedding],
        'n_results': n_results,
        'include': ['documents', 'metadatas', 'distances'],
    }
    if where:
        kwargs['where'] = where

    try:
        raw = collection.query(**kwargs)
    except Exception as exc:
        logger.exception('ChromaDB similarity query failed')
        raise VectorStoreError('Failed to search job embeddings in ChromaDB.') from exc

    ids = (raw.get('ids') or [[]])[0]
    docs = (raw.get('documents') or [[]])[0]
    metas = (raw.get('metadatas') or [[]])[0]
    distances = (raw.get('distances') or [[]])[0]

    results = []
    for chunk_id, doc, meta, dist in zip(ids, docs, metas, distances):
        # Chroma cosine distance = 1 - cosine_similarity
        similarity = round(max(0.0, 1.0 - float(dist)), 4)
        results.append({
            'id': chunk_id,
            'text': doc,
            'metadata': meta or {},
            'distance': float(dist),
            'similarity': similarity,
        })
    return results


def get_vector_store_stats():
    """Return health and count metadata for ChromaDB without failing loudly."""
    cfg = get_ai_config()
    try:
        collection = get_collection()
        return {
            'ready': True,
            'collection': cfg['chroma_collection'],
            'persist_dir': cfg['chroma_persist_dir'],
            'chunk_count': collection.count(),
            'error': None,
        }
    except (VectorStoreError, EmbeddingModelError) as exc:
        return {
            'ready': False,
            'collection': cfg['chroma_collection'],
            'persist_dir': cfg['chroma_persist_dir'],
            'chunk_count': 0,
            'error': str(exc),
        }
