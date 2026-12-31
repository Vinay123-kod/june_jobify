"""Phase 5: Role-aware RAG retriever combining ChromaDB and authoritative Django ORM."""

import logging

# pyrefly: ignore[missing-import]
from django.db.models import Q

# pyrefly: ignore[missing-import]
from delivery.models import JobNotification

from .access_control import (
    ROLE_ADMIN,
    extract_keywords,
    retrieve_admin_analytics_context,
    retrieve_jobseeker_job_catalog_summary,
    retrieve_jobseeker_personal_context,
)
from .config import get_ai_config
from .documents import build_job_document
from .embeddings import EmbeddingModelError
from .vector_store import VectorStoreError, search_similar_jobs

logger = logging.getLogger(__name__)


def _fallback_orm_job_search(question, limit=5):
    """Keyword-based ORM retrieval used only when ChromaDB is unavailable or empty."""
    keywords = extract_keywords(question)
    qs = JobNotification.objects.all().order_by('-posted_date')
    if keywords:
        q_obj = Q()
        for kw in keywords[:6]:
            q_obj |= (
                Q(job_title__icontains=kw)
                | Q(company_name__icontains=kw)
                | Q(job_role__icontains=kw)
                | Q(required_skills__icontains=kw)
                | Q(job_location__icontains=kw)
                | Q(job_description__icontains=kw)
                | Q(experience_required__icontains=kw)
                | Q(employment_type__icontains=kw)
            )
        matched = list(qs.filter(q_obj).distinct()[:limit])
        if matched:
            return matched
    # Return recent jobs so overview questions (e.g. "available jobs") stay grounded
    return list(qs[:limit])


def retrieve_context(question, role, customer=None, top_k=None):
    """Retrieve grounded, role-restricted context for the LLM.

    Returns dict:
      - ``context_text``: formatted text block sent to the SLM
      - ``sources``: list of ``{job_id, job_title, company_name, job_location, similarity}``
      - ``used_vector_db``: bool
      - ``warning``: optional non-fatal warning message
    """
    cfg = get_ai_config()
    k = cfg['top_k'] if top_k is None else max(1, int(top_k))
    used_vector_db = False
    warning = None
    sources = []
    job_sections = []

    total_db_jobs = JobNotification.objects.count()
    if total_db_jobs > 0:
        hits = []
        try:
            hits = search_similar_jobs(question, top_k=k)
            if hits:
                used_vector_db = True
        except (VectorStoreError, EmbeddingModelError) as exc:
            warning = str(exc)
            logger.warning('Vector search unavailable, falling back to Django ORM: %s', exc)

        # Hydrate authoritative records from Django ORM so deleted/stale data is never returned
        seen_ids = set()
        score_map = {}
        ordered_ids = []
        for hit in hits:
            meta = hit.get('metadata') or {}
            job_id = meta.get('job_id')
            if job_id is None:
                continue
            try:
                jid = int(job_id)
            except (TypeError, ValueError):
                continue
            if jid not in seen_ids:
                seen_ids.add(jid)
                ordered_ids.append(jid)
                score_map[jid] = hit.get('similarity')

        if ordered_ids:
            db_jobs = JobNotification.objects.in_bulk(ordered_ids)
            for jid in ordered_ids:
                job = db_jobs.get(jid)
                if job is None:
                    # Deleted from DB -> skip even if vector hadn't been purged yet
                    continue
                job_sections.append(build_job_document(job))
                sources.append({
                    'job_id': job.id,
                    'job_title': job.job_title,
                    'company_name': job.company_name,
                    'job_location': job.job_location,
                    'job_status': job.job_status,
                    'similarity': score_map.get(jid),
                })

        # Fallback if ChromaDB was empty, unavailable, or returned only deleted IDs
        if not job_sections:
            fallback_jobs = _fallback_orm_job_search(question, limit=k)
            for job in fallback_jobs:
                job_sections.append(build_job_document(job))
                sources.append({
                    'job_id': job.id,
                    'job_title': job.job_title,
                    'company_name': job.company_name,
                    'job_location': job.job_location,
                    'job_status': job.job_status,
                    'similarity': None,
                })
            if not used_vector_db and warning is None:
                warning = 'Vector database is not synced yet; using direct database lookup.'

    sections = []

    if role == ROLE_ADMIN:
        sections.append(retrieve_admin_analytics_context(question=question))
    else:
        sections.append(retrieve_jobseeker_job_catalog_summary())
        personal_ctx = retrieve_jobseeker_personal_context(customer)
        if personal_ctx:
            sections.append(f'=== YOUR PERSONAL APPLICATION RECORDS ===\n{personal_ctx}')

    if total_db_jobs == 0:
        sections.append('=== AVAILABLE JOBIFY JOBS ===\nThere are currently no job postings in the Jobify database.')
    elif job_sections:
        joined_jobs = '\n\n---\n\n'.join(job_sections)
        sections.append(f'=== RELEVANT JOBIFY JOB POSTINGS ===\n{joined_jobs}')

    return {
        'context_text': '\n\n'.join(sections),
        'sources': sources,
        'used_vector_db': used_vector_db,
        'warning': warning,
    }
