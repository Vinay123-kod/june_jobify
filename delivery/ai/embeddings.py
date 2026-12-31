"""Phase 3: Generate text embeddings using Sentence Transformers."""

import logging
import threading

from .config import get_ai_config

logger = logging.getLogger(__name__)


class EmbeddingModelError(RuntimeError):
    """Raised when the Sentence Transformers embedding model cannot be loaded or run."""


_model_lock = threading.Lock()
_cached_models = {}


def get_embedding_model(model_name=None):
    """Lazily load and cache a SentenceTransformer model instance."""
    name = model_name or get_ai_config()['embedding_model']
    with _model_lock:
        if name in _cached_models:
            return _cached_models[name]
        try:
            # pyrefly: ignore[missing-import]
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise EmbeddingModelError(
                'The sentence-transformers package is not installed. '
                'Run: pip install sentence-transformers'
            ) from exc

        try:
            logger.info('Loading embedding model: %s', name)
            try:
                # Prefer already-cached local files to avoid slow hub checks when offline
                model = SentenceTransformer(name, local_files_only=True)
            except Exception:
                model = SentenceTransformer(name)
        except Exception as exc:
            logger.exception('Failed to load embedding model %s', name)
            raise EmbeddingModelError(
                f'Failed to load embedding model "{name}". '
                'Check internet access for the initial download or verify the model name.'
            ) from exc

        _cached_models[name] = model
        return model


def embed_texts(texts, model_name=None):
    """Encode a list of strings into a list of float vectors."""
    if not texts:
        return []
    model = get_embedding_model(model_name=model_name)
    try:
        vectors = model.encode(
            list(texts),
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [vector.tolist() if hasattr(vector, 'tolist') else list(vector) for vector in vectors]
    except Exception as exc:
        logger.exception('Embedding generation failed')
        raise EmbeddingModelError('Could not generate text embeddings right now.') from exc


def embed_query(query, model_name=None):
    """Encode a single search query into a float vector."""
    cleaned = (query or '').strip()
    if not cleaned:
        raise EmbeddingModelError('Cannot generate an embedding for an empty query.')
    return embed_texts([cleaned], model_name=model_name)[0]
