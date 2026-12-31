"""Service helpers for fetching, filtering, and importing jobs from the Arbeitnow API."""

from datetime import datetime, timezone as dt_timezone
import html
import json
import logging
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# pyrefly: ignore[missing-import]
from django.conf import settings
# pyrefly: ignore[missing-import]
from django.core.cache import cache

# pyrefly: ignore[missing-import]
from delivery.models import JobNotification

logger = logging.getLogger(__name__)

DEFAULT_API_URL = 'https://www.arbeitnow.com/api/job-board-api'
DEFAULT_TIMEOUT = 10
DEFAULT_CACHE_TTL = 300
DEFAULT_LOGO = (
    'https://images.unsplash.com/photo-1486406146926-c627a92ad1ab'
    '?auto=format&fit=crop&w=400&q=80'
)

_BLOCK_BREAK_RE = re.compile(r'<\s*(br\s*/?|/p|/div|/h[1-6]|/tr|/ul|/ol)\s*>', re.IGNORECASE)
_LI_OPEN_RE = re.compile(r'<\s*li[^>]*>', re.IGNORECASE)
_LI_CLOSE_RE = re.compile(r'<\s*/li\s*>', re.IGNORECASE)
_TAG_RE = re.compile(r'<[^>]+>')
_SCRIPT_STYLE_RE = re.compile(r'<\s*(script|style)[^>]*>.*?<\s*/\s*\1\s*>', re.IGNORECASE | re.DOTALL)
_MULTI_NEWLINE_RE = re.compile(r'\n{3,}')
_MULTI_SPACE_RE = re.compile(r'[ \t]+')


def strip_html(raw_html):
    """Convert HTML job descriptions to safe, readable plain text."""
    if not raw_html:
        return ''
    text = _SCRIPT_STYLE_RE.sub(' ', str(raw_html))
    text = _LI_OPEN_RE.sub('\n- ', text)
    text = _LI_CLOSE_RE.sub('\n', text)
    text = _BLOCK_BREAK_RE.sub('\n', text)
    text = _TAG_RE.sub(' ', text)
    text = html.unescape(text)
    lines = [_MULTI_SPACE_RE.sub(' ', line).strip() for line in text.splitlines()]
    cleaned = '\n'.join(line for line in lines if line)
    return _MULTI_NEWLINE_RE.sub('\n\n', cleaned).strip()


def map_employment_type(job_types):
    """Map Arbeitnow job_types list to JobNotification.EMPLOYMENT_TYPES values."""
    if isinstance(job_types, str):
        tokens = [job_types]
    elif isinstance(job_types, (list, tuple)):
        tokens = [str(item) for item in job_types if item]
    else:
        tokens = []

    joined = ' '.join(tokens).lower()
    if any(keyword in joined for keyword in ('intern', 'werkstudent', 'working student', 'praktik', 'trainee')):
        return 'Internship'
    if any(keyword in joined for keyword in ('part-time', 'part time', 'teilzeit', 'mini job', 'minijob')):
        return 'Part-Time'
    return 'Full-Time'


def parse_created_at(value):
    """Parse Unix timestamp or ISO date string into a timezone-aware UTC datetime."""
    if value is None or value == '':
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=dt_timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(value).strip()
    if text.isdigit():
        try:
            return datetime.fromtimestamp(int(text), tz=dt_timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt_timezone.utc)
        return parsed
    except ValueError:
        return None


def normalize_arbeitnow_job(raw):
    """Normalize a single raw Arbeitnow API job object into a template/model-friendly dict."""
    slug = str(raw.get('slug') or '').strip()
    title = str(raw.get('title') or 'Untitled Role').strip()
    company_name = str(raw.get('company_name') or 'Unknown Company').strip()
    remote = bool(raw.get('remote', False))
    raw_location = str(raw.get('location') or '').strip()

    if raw_location:
        if remote and 'remote' not in raw_location.lower():
            location = f'{raw_location} (Remote)'
        else:
            location = raw_location
    else:
        location = 'Remote' if remote else 'Not specified'

    tags = raw.get('tags') or []
    if not isinstance(tags, list):
        tags = [str(tags)]
    tags = [str(tag).strip() for tag in tags if str(tag).strip()]

    job_types_raw = raw.get('job_types') or []
    if not isinstance(job_types_raw, list):
        job_types_raw = [str(job_types_raw)]
    job_types = [str(jt).strip() for jt in job_types_raw if str(jt).strip()]

    employment_type = map_employment_type(job_types)
    description_text = strip_html(raw.get('description') or '')
    created_at_dt = parse_created_at(raw.get('created_at'))

    url = str(raw.get('url') or '').strip()
    role = tags[0] if tags else (job_types[0] if job_types else 'General')
    skills = ', '.join(tags) if tags else 'See job description'

    return {
        'slug': slug,
        'external_id': f'arbeitnow:{slug}' if slug else '',
        'title': title,
        'company_name': company_name,
        'description': description_text,
        'description_preview': description_text[:220] + ('...' if len(description_text) > 220 else ''),
        'remote': remote,
        'url': url,
        'tags': tags,
        'skills': skills,
        'role': role,
        'job_types': job_types,
        'employment_type': employment_type,
        'location': location,
        'raw_location': raw_location,
        'created_at': created_at_dt,
        'created_at_raw': raw.get('created_at'),
        'created_at_iso': created_at_dt.isoformat() if created_at_dt else None,
        'source': 'arbeitnow',
    }


def build_arbeitnow_url(page=1, visa_sponsorship=None):
    """Build the Arbeitnow Job Board API request URL with validated query parameters."""
    base_url = getattr(settings, 'ARBEITNOW_API_URL', DEFAULT_API_URL)
    params = {'page': max(1, int(page))}
    if visa_sponsorship is True:
        params['visa_sponsorship'] = 'true'
    elif visa_sponsorship is False:
        params['visa_sponsorship'] = 'false'
    return f'{base_url}?{urlencode(params)}'


def fetch_arbeitnow_jobs(page=1, visa_sponsorship=None, use_cache=True):
    """Fetch a page of job postings from the Arbeitnow public API.

    Returns a dict with keys: ``jobs``, ``meta``, ``links``, ``error``, ``from_cache``.
    Network, timeout, and JSON errors are caught and returned in ``error``.
    """
    try:
        page_num = max(1, int(page))
    except (TypeError, ValueError):
        page_num = 1

    cache_key = f'arbeitnow:jobs:p{page_num}:vs{visa_sponsorship}'
    if use_cache:
        cached = cache.get(cache_key)
        if cached is not None:
            result = dict(cached)
            result['from_cache'] = True
            return result

    url = build_arbeitnow_url(page=page_num, visa_sponsorship=visa_sponsorship)
    timeout = getattr(settings, 'ARBEITNOW_API_TIMEOUT', DEFAULT_TIMEOUT)
    cache_ttl = getattr(settings, 'ARBEITNOW_CACHE_TTL', DEFAULT_CACHE_TTL)

    req = Request(
        url,
        headers={
            'Accept': 'application/json',
            'User-Agent': 'Jobify-Django/1.0 (+https://www.arbeitnow.com/)',
        },
    )

    try:
        with urlopen(req, timeout=timeout) as response:
            raw_body = response.read().decode('utf-8')
    except HTTPError as exc:
        logger.warning('Arbeitnow API returned HTTP %s for %s', exc.code, url)
        return {
            'jobs': [],
            'meta': {'current_page': page_num},
            'links': {},
            'error': f'Arbeitnow API returned HTTP {exc.code}. Please try again shortly.',
            'from_cache': False,
        }
    except (URLError, TimeoutError, OSError) as exc:
        logger.warning('Failed to reach Arbeitnow API (%s): %s', url, exc)
        return {
            'jobs': [],
            'meta': {'current_page': page_num},
            'links': {},
            'error': 'Unable to connect to the Arbeitnow API right now. Please try again later.',
            'from_cache': False,
        }

    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning('Invalid JSON from Arbeitnow API: %s', exc)
        return {
            'jobs': [],
            'meta': {'current_page': page_num},
            'links': {},
            'error': 'Received an invalid response from the Arbeitnow API.',
            'from_cache': False,
        }

    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        return {
            'jobs': [],
            'meta': {'current_page': page_num},
            'links': {},
            'error': 'Unexpected response format from the Arbeitnow API.',
            'from_cache': False,
        }

    jobs = [
        normalize_arbeitnow_job(item)
        for item in payload['data']
        if isinstance(item, dict) and item.get('slug')
    ]
    result = {
        'jobs': jobs,
        'meta': payload.get('meta') or {'current_page': page_num},
        'links': payload.get('links') or {},
        'error': None,
        'from_cache': False,
    }

    if use_cache:
        cache.set(cache_key, result, cache_ttl)

    return result


def filter_arbeitnow_jobs(
    jobs,
    q='',
    location='',
    remote_only=False,
    skills='',
    employment_type='',
):
    """Filter normalized Arbeitnow jobs using Jobify search criteria."""
    q_lower = (q or '').strip().lower()
    loc_lower = (location or '').strip().lower()
    skill_tokens = [s.strip().lower() for s in (skills or '').split(',') if s.strip()]
    emp_type = (employment_type or '').strip()

    filtered = []
    for job in jobs:
        if remote_only and not job.get('remote'):
            continue

        if emp_type and emp_type.lower() != 'all':
            if job.get('employment_type', '').lower() != emp_type.lower():
                continue

        if q_lower:
            haystack = ' '.join([
                job.get('title', ''),
                job.get('company_name', ''),
                job.get('description', ''),
                ' '.join(job.get('tags', [])),
            ]).lower()
            if q_lower not in haystack:
                continue

        if loc_lower:
            loc_haystack = f"{job.get('location', '')} {job.get('raw_location', '')}".lower()
            if loc_lower not in loc_haystack:
                continue

        if skill_tokens:
            skill_haystack = ' '.join([
                ' '.join(job.get('tags', [])),
                job.get('title', ''),
                job.get('description', ''),
            ]).lower()
            if not all(token in skill_haystack for token in skill_tokens):
                continue

        filtered.append(job)

    return filtered


def find_arbeitnow_job_by_slug(slug, page=1, visa_sponsorship=None):
    """Look up a normalized Arbeitnow job by slug on a given API page."""
    target_slug = (slug or '').strip()
    if not target_slug:
        return None, 'Missing job identifier.'

    result = fetch_arbeitnow_jobs(page=page, visa_sponsorship=visa_sponsorship, use_cache=True)
    if result['error']:
        return None, result['error']

    for job in result['jobs']:
        if job['slug'] == target_slug:
            return job, None

    return None, 'Job listing was not found on the requested Arbeitnow page.'


def import_arbeitnow_job(job_data):
    """Create or update a local JobNotification record from a normalized Arbeitnow job."""
    slug = (job_data.get('slug') or '').strip()
    if not slug:
        raise ValueError('Arbeitnow job data must include a non-empty slug.')

    external_id = f'arbeitnow:{slug}'[:255]
    defaults = {
        'job_title': (job_data.get('title') or 'Untitled Role')[:200],
        'company_name': (job_data.get('company_name') or 'Unknown Company')[:200],
        'job_description': job_data.get('description') or 'See official job posting for full details.',
        'job_role': (job_data.get('role') or 'General')[:150],
        'required_skills': (job_data.get('skills') or 'See job description')[:300],
        'experience_required': 'Not specified',
        'job_location': (job_data.get('location') or 'Not specified')[:150],
        'employment_type': job_data.get('employment_type') or 'Full-Time',
        'salary_package': 'Competitive / Not disclosed',
        'number_of_openings': 1,
        'application_deadline': None,
        'apply_link': (job_data.get('url') or '')[:500],
        'job_status': 'Active',
        'company_logo': DEFAULT_LOGO,
        'source': 'arbeitnow',
    }
    return JobNotification.objects.update_or_create(
        external_id=external_id,
        defaults=defaults,
    )


def sync_arbeitnow_jobs(pages=1, limit=50, visa_sponsorship=None, use_cache=False):
    """Sync jobs from one or more Arbeitnow API pages into JobNotification."""
    created_count = 0
    updated_count = 0
    processed = 0
    error = None

    max_pages = max(1, int(pages))
    max_items = max(1, int(limit))

    for page_num in range(1, max_pages + 1):
        if processed >= max_items:
            break

        result = fetch_arbeitnow_jobs(
            page=page_num,
            visa_sponsorship=visa_sponsorship,
            use_cache=use_cache,
        )
        if result['error']:
            error = result['error']
            break

        for job_data in result['jobs']:
            if processed >= max_items:
                break
            _, created = import_arbeitnow_job(job_data)
            if created:
                created_count += 1
            else:
                updated_count += 1
            processed += 1

        if not (result.get('links') or {}).get('next'):
            break

    return {
        'created': created_count,
        'updated': updated_count,
        'total': processed,
        'error': error,
    }
