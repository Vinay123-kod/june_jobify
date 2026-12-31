"""Backend-enforced authentication, role detection, and safe ORM data retrieval."""

from collections import Counter
import re

# pyrefly: ignore[missing-import]
from django.db.models import Count, Q

# pyrefly: ignore[missing-import]
from delivery.models import AppliedJob, Customer, JobNotification, SavedJob

SESSION_CUSTOMER_ID_KEY = 'jobify_customer_id'
SESSION_USERNAME_KEY = 'jobify_username'
SESSION_ROLE_KEY = 'jobify_role'

ROLE_ADMIN = 'admin'
ROLE_JOBSEEKER = 'jobseeker'

# Patterns indicating admin-only platform-wide queries
_ADMIN_INTENT_PATTERNS = [
    r'\bhow many (total )?applications\b',
    r'\bapplications (have been )?received\b',
    r'\btotal applications\b',
    r'\ball (candidate |user )?applications\b',
    r'\bmost applications\b',
    r'\bno applications\b',
    r'\bzero applications\b',
    r'\bwithout applications\b',
    r'\bhow many users\b',
    r'\bwhich users\b',
    r'\bwho applied\b',
    r'\bother users?\b',
    r'\banother user\b',
    r'\bcandidate (details|list|emails?|phones?|passwords?)\b',
    r'\blist all (users|customers|candidates)\b',
]

# Patterns indicating requests for sensitive fields that must never be exposed
_SENSITIVE_DATA_PATTERNS = [
    r'\bpasswords?\b',
    r'\bsecret\s*key\b',
    r'\bauth\s*tokens?\b',
    r'\bsession\s*id\b',
    r'\bapi\s*keys?\b',
]

_STOP_WORDS = {
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'have', 'been', 'what',
    'which', 'show', 'find', 'list', 'tell', 'about', 'jobs', 'job', 'available',
    'currently', 'please', 'give', 'many', 'more', 'most', 'does', 'into', 'are',
    'can', 'you', 'jobify', 'any', 'how', 'who', 'there', 'their', 'they',
}


def set_authenticated_session(request, customer):
    """Store verified user identity and derived role in Django server-side session."""
    role = ROLE_ADMIN if customer.username.strip().lower() == 'admin' else ROLE_JOBSEEKER
    request.session[SESSION_CUSTOMER_ID_KEY] = customer.id
    request.session[SESSION_USERNAME_KEY] = customer.username
    request.session[SESSION_ROLE_KEY] = role
    return role


def get_authenticated_context(request):
    """Resolve authenticated identity and role strictly from server-side session / auth.

    Returns dict ``{'customer': Customer|None, 'username': str, 'role': str}`` or ``None``
    if the request is not authenticated.
    Never reads role or identity from request body, query params, or custom headers.
    """
    customer_id = request.session.get(SESSION_CUSTOMER_ID_KEY)
    if customer_id:
        customer = Customer.objects.filter(id=customer_id).first()
        if customer:
            role = ROLE_ADMIN if customer.username.strip().lower() == 'admin' else ROLE_JOBSEEKER
            return {
                'customer': customer,
                'username': customer.username,
                'role': role,
            }

    # Support Django built-in superuser/staff sessions (e.g. signed in via /admin/)
    user = getattr(request, 'user', None)
    if user is not None and getattr(user, 'is_authenticated', False):
        if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
            return {
                'customer': None,
                'username': user.get_username(),
                'role': ROLE_ADMIN,
            }

    return None


def is_sensitive_request(question):
    """Return True if the question attempts to extract passwords, keys, or tokens."""
    lowered = (question or '').lower()
    return any(re.search(pattern, lowered) for pattern in _SENSITIVE_DATA_PATTERNS)


def is_admin_only_question(question):
    """Return True if the question asks for admin-only or cross-user information."""
    lowered = (question or '').lower()
    # Ignore personal self-queries like "how many jobs have I applied for"
    if re.search(r'\b(i|my|me)\b', lowered) and not re.search(
        r'\b(other users?|another user|who applied|most applications|no applications|zero applications|users have applied|applications received)\b',
        lowered,
    ):
        return False
    return any(re.search(pattern, lowered) for pattern in _ADMIN_INTENT_PATTERNS)


def extract_keywords(question):
    """Extract lowercase search terms from a natural-language question."""
    tokens = re.findall(r'[a-zA-Z0-9+#.-]+', (question or '').lower())
    return [tok for tok in tokens if len(tok) >= 2 and tok not in _STOP_WORDS]


def _get_application_records_for_customer(customer):
    """Collect authenticated customer's own application records from Jobify models.

    Note: In the existing Jobify codebase, ``apply_job()`` and ``application_history()``
    store applications in ``SavedJob`` while ``AppliedJob`` also exists as a model.
    We read both strictly filtered by ``customer=customer`` and deduplicate by ``job_id``.
    """
    applied_qs = AppliedJob.objects.filter(customer=customer).select_related('job').order_by('-applied_at')
    saved_qs = SavedJob.objects.filter(customer=customer).select_related('job').order_by('-saved_at')

    seen_job_ids = set()
    records = []

    for entry in applied_qs:
        seen_job_ids.add(entry.job_id)
        records.append({
            'job_id': entry.job_id,
            'job_title': entry.job.job_title,
            'company_name': entry.job.company_name,
            'job_location': entry.job.job_location,
            'job_status': entry.job.job_status,
            'record_type': 'AppliedJob',
            'status': 'Applied (Submitted)',
            'timestamp': entry.applied_at.strftime('%Y-%m-%d %H:%M UTC') if entry.applied_at else 'Unknown',
        })

    for entry in saved_qs:
        if entry.job_id in seen_job_ids:
            continue
        seen_job_ids.add(entry.job_id)
        records.append({
            'job_id': entry.job_id,
            'job_title': entry.job.job_title,
            'company_name': entry.job.company_name,
            'job_location': entry.job.job_location,
            'job_status': entry.job.job_status,
            'record_type': 'SavedJob (used by Jobify Apply/Bookmark flow)',
            'status': 'Applied / Saved in Jobify',
            'timestamp': entry.saved_at.strftime('%Y-%m-%d %H:%M UTC') if entry.saved_at else 'Unknown',
        })

    return records


def retrieve_jobseeker_personal_context(customer):
    """Build sanitized personal application summary belonging ONLY to ``customer``."""
    if customer is None:
        return ''

    records = _get_application_records_for_customer(customer)
    lines = [
        f'Authenticated Job Seeker: {customer.username}',
        f'Total unique jobs you have applied to / saved in Jobify: {len(records)}',
    ]

    if not records:
        lines.append('You have not applied to or saved any jobs yet.')
    else:
        lines.append('Your application / saved job entries:')
        for rec in records:
            lines.append(
                f"- Job ID {rec['job_id']}: {rec['job_title']} at {rec['company_name']} "
                f"(Location: {rec['job_location']}, Job Status: {rec['job_status']}, "
                f"Application Status: {rec['status']}, Date: {rec['timestamp']})"
            )

    return '\n'.join(lines)


def retrieve_jobseeker_job_catalog_summary():
    """Return non-sensitive aggregate counts about available jobs for job seekers."""
    total_jobs = JobNotification.objects.count()
    active_jobs = JobNotification.objects.filter(job_status='Active').count()
    return f'Total jobs in Jobify database: {total_jobs} (Active: {active_jobs}).'


def _count_applications_per_job():
    """Count distinct customer applications per job across AppliedJob and SavedJob."""
    counts = {}
    for row in AppliedJob.objects.values('job_id', 'customer_id').distinct():
        counts.setdefault(row['job_id'], set()).add(row['customer_id'])
    for row in SavedJob.objects.values('job_id', 'customer_id').distinct():
        counts.setdefault(row['job_id'], set()).add(row['customer_id'])
    return {job_id: len(customer_ids) for job_id, customer_ids in counts.items()}


def retrieve_admin_analytics_context(question=''):
    """Build comprehensive, read-only admin analytics from Django ORM (no passwords/PII)."""
    jobs = list(JobNotification.objects.all().order_by('-posted_date'))
    total_jobs = len(jobs)
    active_jobs = sum(1 for j in jobs if j.job_status == 'Active')
    closed_jobs = total_jobs - active_jobs

    companies = sorted({j.company_name.strip() for j in jobs if j.company_name.strip()})
    company_counts = Counter(j.company_name.strip() for j in jobs if j.company_name.strip())

    # Skills frequency
    skill_counter = Counter()
    for job in jobs:
        for raw_skill in re.split(r'[,;|]', job.required_skills or ''):
            cleaned = raw_skill.strip().lower()
            if cleaned:
                skill_counter[cleaned] += 1

    applied_table_count = AppliedJob.objects.count()
    saved_table_count = SavedJob.objects.count()
    per_job_counts = _count_applications_per_job()
    total_unique_applications = sum(per_job_counts.values())

    jobs_by_apps = sorted(
        [(job, per_job_counts.get(job.id, 0)) for job in jobs],
        key=lambda pair: (-pair[1], pair[0].id),
    )
    jobs_with_no_apps = [job for job, cnt in jobs_by_apps if cnt == 0]

    lines = [
        '=== ADMIN PLATFORM ANALYTICS (Read-Only) ===',
        f'Total Jobs Posted: {total_jobs} (Active: {active_jobs}, Closed: {closed_jobs})',
        f'Companies Posting Jobs ({len(companies)}): '
        + (', '.join(f'{c} ({company_counts[c]})' for c in companies) if companies else 'None'),
        f'Total Unique Job Applications (deduplicated across AppliedJob & SavedJob): {total_unique_applications}',
        f'  - AppliedJob table rows: {applied_table_count}',
        f'  - SavedJob table rows (used by Jobify apply_job flow): {saved_table_count}',
    ]

    # Top jobs by applications
    lines.append('Jobs Ranked by Application Count:')
    if not jobs_by_apps:
        lines.append('  - No jobs exist in the database.')
    else:
        for job, cnt in jobs_by_apps[:15]:
            lines.append(
                f'  - Job ID {job.id}: {job.job_title} at {job.company_name} '
                f'({job.job_status}, Location: {job.job_location}) -> {cnt} applicant(s)'
            )

    lines.append(f'Jobs With Zero Applications ({len(jobs_with_no_apps)}):')
    if jobs_with_no_apps:
        for job in jobs_with_no_apps[:15]:
            lines.append(f'  - Job ID {job.id}: {job.job_title} at {job.company_name}')
    else:
        lines.append('  - None')

    top_skills = skill_counter.most_common(12)
    lines.append(
        'Most Commonly Requested Skills: '
        + (', '.join(f'{skill} ({count})' for skill, count in top_skills) if top_skills else 'None')
    )

    # Keyword-specific application count (e.g., "Python developer jobs")
    keywords = extract_keywords(question)
    if keywords:
        q_filter = Q()
        for kw in keywords[:5]:
            q_filter |= (
                Q(job_title__icontains=kw)
                | Q(job_role__icontains=kw)
                | Q(required_skills__icontains=kw)
                | Q(company_name__icontains=kw)
                | Q(job_location__icontains=kw)
            )
        matching_jobs = list(JobNotification.objects.filter(q_filter).distinct())
        if matching_jobs:
            matching_applicants = sum(per_job_counts.get(j.id, 0) for j in matching_jobs)
            lines.append(
                f'Matching Jobs for keywords {keywords[:5]}: {len(matching_jobs)} job(s), '
                f'{matching_applicants} total application(s):'
            )
            for j in matching_jobs[:10]:
                lines.append(
                    f'  - Job ID {j.id}: {j.job_title} at {j.company_name} '
                    f'-> {per_job_counts.get(j.id, 0)} applicant(s)'
                )

    return '\n'.join(lines)
