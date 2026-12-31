"""Local Ollama REST client for running the Small Language Model (SLM)."""

import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import get_ai_config

logger = logging.getLogger(__name__)


class OllamaError(RuntimeError):
    """Base error for Ollama communication issues."""


class OllamaUnavailableError(OllamaError):
    """Raised when the local Ollama server cannot be reached."""


class OllamaModelNotFoundError(OllamaError):
    """Raised when the configured SLM is not downloaded in Ollama."""


class OllamaTimeoutError(OllamaError):
    """Raised when Ollama takes too long to respond."""


def _model_matches(configured_name, available_names):
    target = configured_name.strip().lower()
    for candidate in available_names:
        cand = str(candidate).strip().lower()
        if cand == target:
            return True
        # Match tagless default e.g. 'llama3.2' vs 'llama3.2:latest'
        if ':' not in target and cand == f'{target}:latest':
            return True
    return False


def check_ollama_health(base_url=None, model=None, timeout=4):
    """Check whether Ollama is reachable and the configured model is downloaded."""
    cfg = get_ai_config()
    url_base = (base_url or cfg['ollama_base_url']).rstrip('/')
    target_model = model or cfg['ollama_model']

    req = Request(f'{url_base}/api/tags', headers={'Accept': 'application/json'})
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
    except (URLError, TimeoutError, OSError):
        return {
            'running': False,
            'model': target_model,
            'model_available': False,
            'available_models': [],
            'error': (
                f'Ollama is not running at {url_base}. '
                'Start Ollama with "ollama serve" and try again.'
            ),
        }
    except (json.JSONDecodeError, ValueError):
        return {
            'running': True,
            'model': target_model,
            'model_available': False,
            'available_models': [],
            'error': 'Received an invalid response from Ollama while checking installed models.',
        }

    available_models = [
        item.get('name', '')
        for item in (payload.get('models') or [])
        if isinstance(item, dict) and item.get('name')
    ]
    model_ok = _model_matches(target_model, available_models)
    error = None if model_ok else (
        f'Model "{target_model}" is not downloaded in Ollama. '
        f'Run: ollama pull {target_model}'
    )
    return {
        'running': True,
        'model': target_model,
        'model_available': model_ok,
        'available_models': available_models,
        'error': error,
    }


def generate_chat_completion(messages, model=None, base_url=None, timeout=None, temperature=None):
    """Send chat messages to Ollama /api/chat and return the generated assistant text."""
    cfg = get_ai_config()
    url_base = (base_url or cfg['ollama_base_url']).rstrip('/')
    target_model = model or cfg['ollama_model']
    req_timeout = cfg['ollama_timeout'] if timeout is None else int(timeout)
    temp = cfg['ollama_temperature'] if temperature is None else float(temperature)

    payload = {
        'model': target_model,
        'messages': messages,
        'stream': False,
        'options': {
            'temperature': temp,
        },
    }
    data = json.dumps(payload).encode('utf-8')
    req = Request(
        f'{url_base}/api/chat',
        data=data,
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
        method='POST',
    )

    try:
        with urlopen(req, timeout=req_timeout) as resp:
            raw = resp.read().decode('utf-8')
    except HTTPError as exc:
        err_body = ''
        try:
            err_body = exc.read().decode('utf-8', errors='replace')
        except Exception:
            pass
        if exc.code == 404 or 'not found' in err_body.lower():
            raise OllamaModelNotFoundError(
                f'The model "{target_model}" is not downloaded in Ollama. '
                f'Run "ollama pull {target_model}" in PowerShell and try again.'
            ) from exc
        logger.warning('Ollama HTTP %s error: %s', exc.code, err_body)
        raise OllamaError(f'Ollama returned HTTP {exc.code}. Please check the Ollama service.') from exc
    except TimeoutError as exc:
        logger.warning('Ollama request timed out after %ss', req_timeout)
        raise OllamaTimeoutError(
            'The AI assistant took too long to respond. Please try a shorter question or retry.'
        ) from exc
    except (URLError, OSError) as exc:
        if 'timed out' in str(exc).lower():
            raise OllamaTimeoutError(
                'The AI assistant took too long to respond. Please try a shorter question or retry.'
            ) from exc
        logger.warning('Could not reach Ollama at %s: %s', url_base, exc)
        raise OllamaUnavailableError(
            f'Ollama is not running at {url_base}. Start Ollama ("ollama serve") and try again.'
        ) from exc

    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise OllamaError('Received an invalid JSON response from Ollama.') from exc

    if isinstance(body, dict) and body.get('error'):
        err_text = str(body['error'])
        if 'not found' in err_text.lower():
            raise OllamaModelNotFoundError(
                f'The model "{target_model}" is not downloaded in Ollama. '
                f'Run "ollama pull {target_model}" in PowerShell and try again.'
            )
        raise OllamaError(f'Ollama error: {err_text}')

    message = (body.get('message') or {}) if isinstance(body, dict) else {}
    content = str(message.get('content') or '').strip()
    if not content:
        raise OllamaError('Ollama returned an empty response. Please try asking again.')

    return content
