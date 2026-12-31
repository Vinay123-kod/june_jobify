import pytest

# pyrefly: ignore[missing-import]
from django.core.cache import cache
# pyrefly: ignore[missing-import]
from django.test import Client
# pyrefly: ignore[missing-import]
from django.urls import reverse

# pyrefly: ignore[missing-import]
from delivery.models import AppliedJob, Customer, JobNotification, SavedJob


@pytest.fixture(autouse=True)
def _disable_chroma_auto_sync(settings):
    """Prevent pytest runs from modifying the real chroma_db/ directory."""
    settings.CHROMA_AUTO_SYNC = False
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def admin_customer(db):
    return Customer.objects.create(
        username='admin',
        password='admin_password',
        email='admin@jobify.test',
        mobile='9999999999',
        address='HQ',
    )


@pytest.fixture
def alice(db):
    return Customer.objects.create(
        username='alice',
        password='alice_password',
        email='alice@jobify.test',
        mobile='8888888888',
        address='Bangalore',
    )


@pytest.fixture
def bob(db):
    return Customer.objects.create(
        username='bob',
        password='bob_password',
        email='bob@jobify.test',
        mobile='7777777777',
        address='Pune',
    )


@pytest.fixture
def sample_jobs(db):
    python_job = JobNotification.objects.create(
        job_title='Python Backend Developer',
        company_name='Wipro',
        job_description='Build Django APIs and SQL services.',
        job_role='Backend Developer',
        required_skills='Python, Django, SQL',
        experience_required='0-2 years',
        job_location='Bangalore',
        employment_type='Full-Time',
        salary_package='900000',
        number_of_openings=2,
        apply_link='https://careers.wipro.example/python',
        job_status='Active',
    )
    java_job = JobNotification.objects.create(
        job_title='Java Engineer',
        company_name='Infosys',
        job_description='Develop Spring Boot microservices.',
        job_role='Software Engineer',
        required_skills='Java, Spring Boot',
        experience_required='2-4 years',
        job_location='Pune',
        employment_type='Full-Time',
        salary_package='1200000',
        number_of_openings=1,
        apply_link='https://careers.infosys.example/java',
        job_status='Active',
    )
    return {'python': python_job, 'java': java_job}


@pytest.fixture
def alice_with_application(alice, sample_jobs):
    SavedJob.objects.create(customer=alice, job=sample_jobs['python'])
    return alice


@pytest.fixture
def bob_with_application(bob, sample_jobs):
    AppliedJob.objects.create(customer=bob, job=sample_jobs['java'])
    return bob


@pytest.fixture
def admin_client_session(admin_customer):
    c = Client()
    resp = c.post(reverse('signin'), {
        'username': admin_customer.username,
        'password': admin_customer.password,
    })
    assert resp.status_code == 200
    return c


@pytest.fixture
def alice_client_session(alice):
    c = Client()
    resp = c.post(reverse('signin'), {
        'username': alice.username,
        'password': alice.password,
    })
    assert resp.status_code == 200
    return c
