"""Phase 2: Split lengthy job descriptions into overlapping chunks with metadata."""

from .config import get_ai_config
from .documents import build_job_document, build_job_header, build_job_metadata


def chunk_text(text, chunk_size=500, overlap=100):
    """Split text into overlapping chunks along paragraph/sentence/word boundaries."""
    cleaned = (text or '').strip()
    if not cleaned:
        return []

    chunk_size = max(100, int(chunk_size))
    overlap = max(0, min(int(overlap), chunk_size // 2))

    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks = []
    start = 0
    length = len(cleaned)

    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            # Prefer breaking cleanly at paragraph, newline, sentence, or space
            for sep in ('\n\n', '\n', '. ', '; ', ' '):
                idx = cleaned.rfind(sep, start + chunk_size // 2, end)
                if idx != -1:
                    end = idx + len(sep)
                    break

        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= length:
            break

        next_start = max(start + 1, end - overlap)
        start = next_start

    return chunks


def build_job_chunks(job, chunk_size=None, overlap=None):
    """Convert a JobNotification record into ChromaDB-ready chunk dicts."""
    cfg = get_ai_config()
    size = cfg['chunk_size'] if chunk_size is None else chunk_size
    ov = cfg['chunk_overlap'] if overlap is None else overlap

    full_doc = build_job_document(job)
    base_meta = build_job_metadata(job)

    if len(full_doc) <= size:
        text_chunks = [full_doc]
    else:
        header = build_job_header(job)
        desc_chunks = chunk_text(job.job_description or '', chunk_size=size, overlap=ov)
        if not desc_chunks:
            text_chunks = [full_doc]
        else:
            text_chunks = [f'{header}\nDescription excerpt:\n{part}' for part in desc_chunks]

    total = len(text_chunks)
    results = []
    for index, chunk_body in enumerate(text_chunks):
        metadata = dict(base_meta)
        metadata['chunk_index'] = index
        metadata['total_chunks'] = total
        results.append({
            'id': f'job_{job.id}_chunk_{index}',
            'text': chunk_body,
            'metadata': metadata,
        })
    return results
