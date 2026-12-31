"""Django signals to keep ChromaDB synchronized with JobNotification changes."""

import logging

# pyrefly: ignore[missing-import]
from django.db.models.signals import post_delete, post_save
# pyrefly: ignore[missing-import]
from django.dispatch import receiver

from .ai.config import get_ai_config
from .ai.embeddings import EmbeddingModelError
from .ai.vector_store import VectorStoreError, delete_job_vectors, upsert_job_vectors
from .models import JobNotification

logger = logging.getLogger(__name__)


@receiver(post_save, sender=JobNotification, dispatch_uid='jobify_sync_job_to_chroma')
def sync_job_on_save(sender, instance, **kwargs):
    """Update embeddings whenever a JobNotification is created or modified."""
    if not get_ai_config()['chroma_auto_sync']:
        return
    try:
        upsert_job_vectors(instance)
    except (VectorStoreError, EmbeddingModelError) as exc:
        # Never block admin CRUD operations if vector store / model is temporarily offline
        logger.warning('Skipped ChromaDB sync on save for job_id=%s: %s', instance.id, exc)
    except Exception:
        logger.exception('Unexpected error syncing job_id=%s to ChromaDB', instance.id)


@receiver(post_delete, sender=JobNotification, dispatch_uid='jobify_delete_job_from_chroma')
def remove_job_on_delete(sender, instance, **kwargs):
    """Remove embeddings whenever a JobNotification is deleted."""
    if not get_ai_config()['chroma_auto_sync']:
        return
    try:
        delete_job_vectors(instance.id)
    except VectorStoreError as exc:
        logger.warning('Skipped ChromaDB delete for job_id=%s: %s', instance.id, exc)
    except Exception:
        logger.exception('Unexpected error deleting job_id=%s from ChromaDB', instance.id)
