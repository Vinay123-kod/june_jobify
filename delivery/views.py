# pyrefly: ignore[missing-import]
from datetime import datetime
import json
from urllib.parse import urlencode
# pyrefly: ignore[missing-import]
from django.contrib import messages
# pyrefly: ignore[missing-import]
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, JsonResponse# pyrefly: ignore[missing-import]
# pyrefly: ignore[missing-import]
from django.views.decorators.http import require_GET, require_POST
# pyrefly: ignore[missing-import]
from .models import JobNotification, SavedJob
from .models import Customer# pyrefly: ignore[missing-import]
# pyrefly: ignore[missing-import]
from .ai.access_control import get_authenticated_context, set_authenticated_session
from .ai.service import generate_chat_response, get_chatbot_status
from .services.arbeitnow import (
    fetch_arbeitnow_jobs,
    filter_arbeitnow_jobs,
    find_arbeitnow_job_by_slug,
    import_arbeitnow_job,
    sync_arbeitnow_jobs,
)



# Create your views here.
def index(request):
    return render(request,'delivery/index.html') 

def open_signup(request):
    return render(request,'delivery/signup.html')

def signup(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        email = request.POST.get('email')
        mobile = request.POST.get('mobile')
        address = request.POST.get('address')
        try:
            Customer.objects.get(username = username)
            return HttpResponse("Duplicate username!")
        except:
            Customer.objects.create(
                username = username,
                password = password,
                email = email,
                mobile = mobile,
                address = address,
            )
    return render(request,'delivery/signin.html')

def open_signin(request):
    return render(request,'delivery/signin.html')

def signin(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        try:
            customer = Customer.objects.get(username=username, password=password)
            role = set_authenticated_session(request, customer)

            if role == 'admin':
                return render(request, 'delivery/admin_home.html', {'username': customer.username})
            else:
                job = JobNotification.objects.all()
                return render(request, 'delivery/jobseeker_home.html', {
                    "job": job,
                    "jobs": job,
                    "username": customer.username,
                })

        except Customer.DoesNotExist:
            return HttpResponse("Please signup before signin")

    return render(request, 'signin.html')

def signout(request):
    request.session.flush()
    return redirect('open_signin')

def open_add_job(request):
    return render(request, 'delivery/add_job.html')

def add_job(request):
    if request.method == 'POST':
        job_title = request.POST.get('job_title', '').strip() or request.POST.get('name', '').strip()
        company_name = request.POST.get('company_name', '').strip() or request.POST.get('name', '').strip()
        job_description = request.POST.get('job_description', '').strip() or 'Exciting opportunity to work with our team.'
        job_role = request.POST.get('job_role', '').strip() or request.POST.get('cuisine', '').strip() or 'Developer'
        required_skills = request.POST.get('required_skills', '').strip() or 'Problem Solving, Communication'
        experience_required = request.POST.get('experience_required', '').strip() or '0-2 years'
        job_location = request.POST.get('job_location', '').strip() or 'Remote / Bangalore'
        employment_type = request.POST.get('employment_type', 'Full-Time').strip()
        salary_package = request.POST.get('salary_package', '').strip() or 'Competitive'
        number_of_openings = request.POST.get('number_of_openings', '1').strip()
        application_deadline_str = request.POST.get('application_deadline', '').strip()
        apply_link = request.POST.get('apply_link', '').strip() or '#'
        
        try:
            JobNotification.objects.get(company_name=company_name)
            return HttpResponse("Duplicate company name!")
        except JobNotification.DoesNotExist:
            
            application_deadline = None
            JobNotification.objects.create(
            job_title=job_title,
            company_name=company_name,
            job_description=job_description,
            job_role=job_role,
            required_skills=required_skills,
            experience_required=experience_required,
            job_location=job_location,
            employment_type=employment_type,
            salary_package=salary_package,
            number_of_openings=number_of_openings,
            application_deadline=application_deadline,
            apply_link=apply_link
        )
        return HttpResponse("Job notification added Successfully!")
# pyrefly: ignore[invalid-syntax]
    return render(request, 'delivery/admin_home.html')


def admin_home(request):
    return render(request, 'delivery/admin_home.html')

def show_job(request):
    """View and manage all posted jobs (Admin view)."""
    jobs = JobNotification.objects.all()
    return render(request, 'delivery/show_job.html', {
        'jobList': jobs,
    })
def open_update_job(request, job_id):
    try:
        job = JobNotification.objects.get(id=job_id)
        return render(request, 'delivery/update_job.html', {'job': job})
    except JobNotification.DoesNotExist:
        return HttpResponse("Job not found.")

def update_job(request, job_id=None, restaurant_id=None):
    """Update all 14 fields of an existing Job Notification."""
    jid = job_id or restaurant_id
    job = get_object_or_404(JobNotification, id=jid)

    if request.method == 'POST':
        job.job_title = request.POST.get('job_title', job.job_title).strip()
        job.company_name = request.POST.get('company_name', job.company_name).strip()
        job.job_description = request.POST.get('job_description', job.job_description).strip()
        job.job_role = request.POST.get('job_role', job.job_role).strip()
        job.required_skills = request.POST.get('required_skills', job.required_skills).strip()
        job.experience_required = request.POST.get('experience_required', job.experience_required).strip()
        job.job_location = request.POST.get('job_location', job.job_location).strip()
        job.employment_type = request.POST.get('employment_type', job.employment_type).strip()
        job.salary_package = request.POST.get('salary_package', job.salary_package).strip()

        openings_str = request.POST.get('number_of_openings')
        if openings_str:
            try:
                job.number_of_openings = max(1, int(openings_str))
            except ValueError:
                pass

        deadline_str = request.POST.get('application_deadline', '').strip()
        if deadline_str:
            try:
                job.application_deadline = datetime.strptime(deadline_str, '%Y-%m-%d').date()
            except ValueError:
                pass

        job.apply_link = request.POST.get('apply_link', job.apply_link).strip()
        job.job_status = request.POST.get('job_status', job.job_status).strip()

        logo_str = request.POST.get('company_logo', '').strip() or request.POST.get('picture', '').strip()
        if logo_str:
            job.company_logo = logo_str

        job.save()
        return redirect('show_job')
    return redirect('open_update_job', job_id=jid)
 
def delete_job(request, job_id):
    try:
        job = JobNotification.objects.get(id=job_id)
        job.delete()
        return redirect('show_job')
    except JobNotification.DoesNotExist:
        return HttpResponse("Job not found.")

def job_details(request, job_id, username):   
    job = get_object_or_404(JobNotification, id=job_id)
    return render(request, 'delivery/view_details.html',
        {'job': job, 'username': username})

def save_job(request, job_id, username):
    customer = get_object_or_404(
        Customer,
        username=username
    )
    job = get_object_or_404(
        JobNotification,
        id=job_id
    )
    SavedJob.objects.get_or_create(
        customer=customer,
        job=job
    )
    return redirect('saved_jobs', username=username)

def saved_jobs(request, username):
    customer = get_object_or_404(Customer, username=username)
    saved_entries = customer.saved_jobs.all()
    return render(request, 'delivery/saved_jobs.html',
                   {'saved_entries': saved_entries, 'username': username})

def remove_saved_job(request, saved_id, username):
    saved_job = get_object_or_404(SavedJob, id=saved_id)
    saved_job.delete()
    return redirect('saved_jobs', username=username)

def apply_job(request, job_id, username):
    customer = get_object_or_404(Customer, username=username)
    job = get_object_or_404(JobNotification, id=job_id)

    # Check if the job has already been applied for by the customer
    if SavedJob.objects.filter(customer=customer, job=job).exists():
        return HttpResponse("You have already applied for this job.")

    # Create a new SavedJob entry to represent the application
    SavedJob.objects.create(customer=customer, job=job)

    return redirect('jobseeker_home', username=username)

def application_history(request, username):
    customer = get_object_or_404(Customer, username=username)
    applied_jobs = customer.saved_jobs.all()
    return render(request, 'delivery/applications.html',
                  {'applied_jobs': applied_jobs, 'username': username})

def jobseeker_home(request, username):
    job = JobNotification.objects.all()
    return render(request, 'delivery/jobseeker_home.html', {
        "job": job,
        "jobs": job,
        "username": username,
    })


def _parse_visa_param(value):
    text = (value or '').strip().lower()
    if text in ('true', '1', 'yes'):
        return True
    if text in ('false', '0', 'no'):
        return False
    return None


def _parse_bool_param(value):
    return (value or '').strip().lower() in ('true', '1', 'yes', 'on')


def _parse_page_param(value):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def external_jobs(request, username):
    """Browse live job postings from the Arbeitnow API with filters and pagination."""
    q = request.GET.get('q', '').strip()
    location = request.GET.get('location', '').strip()
    skills = request.GET.get('skills', '').strip()
    employment_type = request.GET.get('employment_type', 'All').strip()
    remote_only = _parse_bool_param(request.GET.get('remote'))
    visa_param = request.GET.get('visa', '').strip().lower()
    visa_filter = _parse_visa_param(visa_param)
    page = _parse_page_param(request.GET.get('page', 1))

    api_result = fetch_arbeitnow_jobs(
        page=page,
        visa_sponsorship=visa_filter,
        use_cache=True,
    )
    jobs = filter_arbeitnow_jobs(
        api_result['jobs'],
        q=q,
        location=location,
        remote_only=remote_only,
        skills=skills,
        employment_type=employment_type,
    )

    external_ids = [item['external_id'] for item in jobs if item.get('external_id')]
    imported_map = dict(
        JobNotification.objects.filter(external_id__in=external_ids).values_list('external_id', 'id')
    )
    for item in jobs:
        item['local_job_id'] = imported_map.get(item.get('external_id'))

    links = api_result.get('links') or {}
    meta = api_result.get('meta') or {}
    current_page = meta.get('current_page') or page

    filter_params = {}
    if q:
        filter_params['q'] = q
    if location:
        filter_params['location'] = location
    if skills:
        filter_params['skills'] = skills
    if employment_type and employment_type != 'All':
        filter_params['employment_type'] = employment_type
    if remote_only:
        filter_params['remote'] = '1'
    if visa_param in ('true', 'false'):
        filter_params['visa'] = visa_param

    prev_query = urlencode({**filter_params, 'page': current_page - 1}) if current_page > 1 else ''
    next_query = urlencode({**filter_params, 'page': current_page + 1}) if links.get('next') else ''

    return render(request, 'delivery/external_jobs.html', {
        'username': username,
        'jobs': jobs,
        'total_fetched': len(api_result['jobs']),
        'error': api_result['error'],
        'from_cache': api_result['from_cache'],
        'q': q,
        'location': location,
        'skills': skills,
        'employment_type': employment_type,
        'remote_only': remote_only,
        'visa': visa_param,
        'current_page': current_page,
        'has_prev': bool(links.get('prev')) or current_page > 1,
        'has_next': bool(links.get('next')),
        'prev_query': prev_query,
        'next_query': next_query,
        'has_active_filters': bool(filter_params),
        'is_all': employment_type in ('', 'All'),
        'is_full_time': employment_type == 'Full-Time',
        'is_part_time': employment_type == 'Part-Time',
        'is_internship': employment_type == 'Internship',
    })


def import_external_job(request, username):
    """Import an Arbeitnow job posting into local JobNotification records."""
    if request.method != 'POST':
        return redirect('external_jobs', username=username)

    slug = request.POST.get('slug', '').strip()
    page = _parse_page_param(request.POST.get('page', 1))
    visa_filter = _parse_visa_param(request.POST.get('visa'))
    action = request.POST.get('action', 'import').strip().lower()

    job_data, error = find_arbeitnow_job_by_slug(
        slug=slug,
        page=page,
        visa_sponsorship=visa_filter,
    )
    if error or not job_data:
        messages.error(request, error or 'Could not import the selected Arbeitnow job.')
        return redirect('external_jobs', username=username)

    local_job, created = import_arbeitnow_job(job_data)

    if action == 'save':
        customer = get_object_or_404(Customer, username=username)
        SavedJob.objects.get_or_create(customer=customer, job=local_job)
        messages.success(request, f'Saved "{local_job.job_title}" from Arbeitnow.')
        return redirect('saved_jobs', username=username)

    if action == 'view':
        return redirect('job_details', job_id=local_job.id, username=username)

    verb = 'Imported' if created else 'Updated'
    messages.success(request, f'{verb} "{local_job.job_title}" into Jobify listings.')
    return redirect('external_jobs', username=username)


def admin_sync_arbeitnow(request):
    """Admin action to sync Arbeitnow job postings into the local database."""
    if request.method != 'POST':
        return redirect('show_job')

    try:
        pages = min(5, max(1, int(request.POST.get('pages', 1))))
    except (TypeError, ValueError):
        pages = 1
    try:
        limit = min(300, max(1, int(request.POST.get('limit', 25))))
    except (TypeError, ValueError):
        limit = 25

    visa_filter = _parse_visa_param(request.POST.get('visa'))
    summary = sync_arbeitnow_jobs(
        pages=pages,
        limit=limit,
        visa_sponsorship=visa_filter,
        use_cache=False,
    )

    if summary['error'] and summary['total'] == 0:
        messages.error(request, summary['error'])
    else:
        msg = (
            f"Arbeitnow sync complete: {summary['created']} new, "
            f"{summary['updated']} updated ({summary['total']} processed)."
        )
        if summary['error']:
            messages.warning(request, f"{msg} Warning: {summary['error']}")
        else:
            messages.success(request, msg)

    return redirect('show_job')


def api_arbeitnow_jobs(request):
    """JSON endpoint proxying filtered job postings from the Arbeitnow public API."""
    q = request.GET.get('q', '').strip()
    location = request.GET.get('location', '').strip()
    skills = request.GET.get('skills', '').strip()
    employment_type = request.GET.get('employment_type', '').strip()
    remote_only = _parse_bool_param(request.GET.get('remote'))
    visa_filter = _parse_visa_param(request.GET.get('visa'))
    page = _parse_page_param(request.GET.get('page', 1))

    api_result = fetch_arbeitnow_jobs(
        page=page,
        visa_sponsorship=visa_filter,
        use_cache=True,
    )
    filtered = filter_arbeitnow_jobs(
        api_result['jobs'],
        q=q,
        location=location,
        remote_only=remote_only,
        skills=skills,
        employment_type=employment_type,
    )

    serialized = [
        {
            'slug': item['slug'],
            'external_id': item['external_id'],
            'title': item['title'],
            'company_name': item['company_name'],
            'location': item['location'],
            'remote': item['remote'],
            'employment_type': item['employment_type'],
            'job_types': item['job_types'],
            'tags': item['tags'],
            'role': item['role'],
            'url': item['url'],
            'description_preview': item['description_preview'],
            'created_at': item['created_at_iso'],
            'source': item['source'],
        }
        for item in filtered
    ]

    status_code = 502 if api_result['error'] else 200
    return JsonResponse(
        {
            'count': len(serialized),
            'total_fetched': len(api_result['jobs']),
            'jobs': serialized,
            'meta': api_result['meta'],
            'links': api_result['links'],
            'from_cache': api_result['from_cache'],
            'error': api_result['error'],
        },
        status=status_code,
    )


@require_GET
def chatbot_status(request):
    """Return authenticated user's chatbot config, suggestions, and AI health status."""
    auth_ctx = get_authenticated_context(request)
    if auth_ctx is None:
        return JsonResponse(
            {
                'error': 'Please sign in to use Jobify AI Assistant.',
                'error_code': 'unauthenticated',
            },
            status=401,
        )

    status_payload = get_chatbot_status(
        role=auth_ctx['role'],
        username=auth_ctx['username'],
    )
    return JsonResponse(status_payload, status=200)


@require_POST
def chatbot_message(request):
    """CSRF-protected, session-authenticated endpoint for Jobify AI Assistant chat."""
    auth_ctx = get_authenticated_context(request)
    if auth_ctx is None:
        return JsonResponse(
            {
                'error': 'Please sign in to use Jobify AI Assistant.',
                'error_code': 'unauthenticated',
            },
            status=401,
        )

    try:
        body = json.loads(request.body.decode('utf-8')) if request.body else {}
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return JsonResponse(
            {
                'error': 'Invalid request format. Please send valid JSON.',
                'error_code': 'invalid_json',
            },
            status=400,
        )

    if not isinstance(body, dict):
        return JsonResponse(
            {
                'error': 'Invalid request payload.',
                'error_code': 'invalid_payload',
            },
            status=400,
        )

    # Strictly ignore any role/username fields sent by the client; always use server session
    question = body.get('message', '')
    history = body.get('history', [])
    if not isinstance(question, str):
        return JsonResponse(
            {
                'error': 'Message must be a text string.',
                'error_code': 'invalid_message',
            },
            status=400,
        )
    if not isinstance(history, list):
        history = []

    result = generate_chat_response(
        question=question,
        role=auth_ctx['role'],
        customer=auth_ctx['customer'],
        history=history,
    )
    return JsonResponse(result['payload'], status=result['status'])