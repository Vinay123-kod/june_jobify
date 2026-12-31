"""High-level orchestration for Jobify AI Assistant chatbot responses."""

from .access_control import (
    ROLE_ADMIN,
    is_admin_only_question,
    is_sensitive_request,
)
from .config import get_ai_config
from .ollama_client import (
    OllamaError,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    OllamaUnavailableError,
    check_ollama_health,
    generate_chat_completion,
)
from .prompts import build_messages
from .retriever import retrieve_context
from .vector_store import get_vector_store_stats

WELCOME_MESSAGES = {
    ROLE_ADMIN: (
        'Hello, Admin! Welcome to Jobify AI Assistant. I can help you analyze job postings, '
        'companies, commonly requested skills, and application statistics in read-only mode. '
        'How can I assist you today?'
    ),
    'jobseeker': (
        'Hello! Welcome to Jobify AI Assistant. I can help you discover jobs, understand '
        'job requirements, and track your applications. How can I help you today?'
    ),
}

SUGGESTED_QUESTIONS = {
    ROLE_ADMIN: [
        'How many jobs are currently available?',
        'Which companies have posted jobs?',
        'How many applications have been received?',
        'Which jobs have received the most applications?',
        'Show jobs that have no applications.',
        'What skills are most commonly requested?',
    ],
    'jobseeker': [
        'Find Python developer jobs available in Jobify.',
        'Which jobs require Python and SQL?',
        'How many jobs have I applied for?',
        'What is the current status of my applications?',
        'Which companies are hiring in Bangalore?',
        'Tips for a Python backend developer interview?',
    ],
}


def get_chatbot_status(role, username):
    """Return UI configuration and live health info for the chatbot widget."""
    cfg = get_ai_config()
    ollama_health = check_ollama_health()
    vector_stats = get_vector_store_stats()

    return {
        'role': role,
        'username': username,
        'welcome_message': WELCOME_MESSAGES.get(role, WELCOME_MESSAGES['jobseeker']),
        'suggestions': SUGGESTED_QUESTIONS.get(role, SUGGESTED_QUESTIONS['jobseeker']),
        'model': cfg['ollama_model'],
        'ollama': {
            'running': ollama_health['running'],
            'model_available': ollama_health['model_available'],
            'error': ollama_health['error'],
        },
        'vector_db': {
            'ready': vector_stats['ready'],
            'chunk_count': vector_stats['chunk_count'],
            'error': vector_stats['error'],
        },
    }


def generate_chat_response(question, role, customer=None, history=None):
    """Validate, authorize, retrieve RAG context, and generate an SLM answer.

    Returns dict ``{'ok': bool, 'status': int, 'payload': dict}`` suitable for ``JsonResponse``.
    """
    cfg = get_ai_config()
    cleaned_question = (question or '').strip()

    if not cleaned_question:
        return {
            'ok': False,
            'status': 400,
            'payload': {
                'error': 'Please enter a question before sending.',
                'error_code': 'empty_question',
            },
        }

    if len(cleaned_question) > cfg['max_question_length']:
        return {
            'ok': False,
            'status': 400,
            'payload': {
                'error': f'Your question is too long. Please keep it under {cfg["max_question_length"]} characters.',
                'error_code': 'question_too_long',
            },
        }

    # Block attempts to extract sensitive credentials/secrets
    if is_sensitive_request(cleaned_question):
        return {
            'ok': False,
            'status': 403,
            'payload': {
                'error': 'For security reasons, I cannot access or share passwords, API keys, or authentication tokens.',
                'error_code': 'sensitive_request_blocked',
            },
        }

    # Enforce strict backend RBAC before retrieving any data or invoking the LLM
    if role != ROLE_ADMIN and is_admin_only_question(cleaned_question):
        return {
            'ok': False,
            'status': 403,
            'payload': {
                'error': (
                    'Sorry, that information is restricted to administrators. '
                    'As a job seeker, I can help you explore available jobs and track your own applications.'
                ),
                'error_code': 'admin_only_forbidden',
            },
        }

    # Phase 5: Retrieval (ChromaDB + authoritative Django ORM + RBAC scoping)
    retrieval = retrieve_context(
        question=cleaned_question,
        role=role,
        customer=customer,
        top_k=cfg['top_k'],
    )

    # Phase 6: Prompt construction & local SLM generation via Ollama
    messages = build_messages(
        role=role,
        question=cleaned_question,
        context_text=retrieval['context_text'],
        history=history,
        max_history_turns=cfg['max_history_turns'],
    )

    try:
        answer = generate_chat_completion(messages=messages)
    except OllamaUnavailableError as exc:
        return {
            'ok': False,
            'status': 503,
            'payload': {'error': str(exc), 'error_code': 'ollama_unavailable'},
        }
    except OllamaModelNotFoundError as exc:
        return {
            'ok': False,
            'status': 503,
            'payload': {'error': str(exc), 'error_code': 'ollama_model_missing'},
        }
    except OllamaTimeoutError as exc:
        return {
            'ok': False,
            'status': 504,
            'payload': {'error': str(exc), 'error_code': 'ollama_timeout'},
        }
    except OllamaError as exc:
        return {
            'ok': False,
            'status': 502,
            'payload': {'error': str(exc), 'error_code': 'ollama_error'},
        }

    return {
        'ok': True,
        'status': 200,
        'payload': {
            'answer': answer,
            'role': role,
            'sources': retrieval['sources'],
            'used_vector_db': retrieval['used_vector_db'],
            'warning': retrieval['warning'],
            'model': cfg['ollama_model'],
        },
    }
