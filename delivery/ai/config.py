"""Centralized configuration for the Jobify AI Assistant RAG pipeline."""

from pathlib import Path

# pyrefly: ignore[missing-import]
from django.conf import settings


def get_ai_config():
    """Return current AI settings with safe defaults."""
    base_dir = Path(getattr(settings, 'BASE_DIR', Path(__file__).resolve().parents[2]))
    return {
        'ollama_base_url': getattr(settings, 'OLLAMA_BASE_URL', 'http://127.0.0.1:11434').rstrip('/'),
        'ollama_model': getattr(settings, 'OLLAMA_MODEL', 'llama3.2:3b'),
        'ollama_timeout': int(getattr(settings, 'OLLAMA_TIMEOUT', 60)),
        'ollama_temperature': float(getattr(settings, 'OLLAMA_TEMPERATURE', 0.2)),
        'embedding_model': getattr(
            settings,
            'EMBEDDING_MODEL_NAME',
            'sentence-transformers/all-MiniLM-L6-v2',
        ),
        'chroma_persist_dir': str(
            getattr(settings, 'CHROMA_PERSIST_DIR', base_dir / 'chroma_db')
        ),
        'chroma_collection': getattr(settings, 'CHROMA_COLLECTION_NAME', 'jobify_jobs'),
        'chroma_auto_sync': bool(getattr(settings, 'CHROMA_AUTO_SYNC', True)),
        'chunk_size': int(getattr(settings, 'RAG_CHUNK_SIZE', 500)),
        'chunk_overlap': int(getattr(settings, 'RAG_CHUNK_OVERLAP', 100)),
        'top_k': int(getattr(settings, 'RAG_TOP_K', 5)),
        'max_question_length': int(getattr(settings, 'CHATBOT_MAX_QUESTION_LENGTH', 1000)),
        'max_history_turns': int(getattr(settings, 'CHATBOT_MAX_HISTORY_TURNS', 6)),
    }
