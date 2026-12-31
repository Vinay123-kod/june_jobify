import json
from unittest.mock import patch

import pytest
# pyrefly: ignore[missing-import]
from django.urls import reverse

# pyrefly: ignore[missing-import]
from delivery.ai.access_control import SESSION_CUSTOMER_ID_KEY, SESSION_ROLE_KEY
# pyrefly: ignore[missing-import]
from delivery.models import Customer, JobNotification, SavedJob


@pytest.mark.auth
def test_signup_creates_customer_and_rejects_duplicate(client, db):
    payload = {
        'username': 'charlie',
        'password': 'secret',
        'email': 'charlie@jobify.test',
        'mobile': '1231231234',
        'address': 'Chennai',
    }
    resp1 = client.post(reverse('signup'), payload)
    assert resp1.status_code == 200
    assert Customer.objects.filter(username='charlie').exists()

    resp2 = client.post(reverse('signup'), payload)
    assert resp2.status_code == 200
    assert b'Duplicate username' in resp2.content


@pytest.mark.auth
def test_signin_sets_role_in_session(client, admin_customer, alice):
    admin_resp = client.post(reverse('signin'), {
        'username': admin_customer.username,
        'password': admin_customer.password,
    })
    assert admin_resp.status_code == 200
    assert client.session[SESSION_ROLE_KEY] == 'admin'
    assert client.session[SESSION_CUSTOMER_ID_KEY] == admin_customer.id

    client.get(reverse('signout'))
    assert SESSION_CUSTOMER_ID_KEY not in client.session

    user_resp = client.post(reverse('signin'), {
        'username': alice.username,
        'password': alice.password,
    })
    assert user_resp.status_code == 200
    assert client.session[SESSION_ROLE_KEY] == 'jobseeker'


@pytest.mark.auth
def test_signin_invalid_credentials(client, db):
    resp = client.post(reverse('signin'), {
        'username': 'nobody',
        'password': 'wrong',
    })
    assert resp.status_code == 200
    assert b'Please signup before signin' in resp.content


@pytest.mark.jobs
def test_admin_add_update_delete_job_flow(admin_client_session, db):
    # Create
    add_resp = admin_client_session.post(reverse('add_job'), {
        'job_title': 'Data Engineer',
        'company_name': 'DataCorp',
        'job_description': 'Build ETL pipelines.',
        'job_role': 'Data Engineer',
        'required_skills': 'Python, SQL, Spark',
        'experience_required': '1-3 years',
        'job_location': 'Hyderabad',
        'employment_type': 'Full-Time',
        'salary_package': '1100000',
        'number_of_openings': '2',
        'apply_link': 'https://datacorp.example/apply',
    })
    assert add_resp.status_code == 200
    job = JobNotification.objects.get(company_name='DataCorp')
    assert job.job_title == 'Data Engineer'

    # List
    show_resp = admin_client_session.get(reverse('show_job'))
    assert show_resp.status_code == 200
    assert b'DataCorp' in show_resp.content

    # Update
    upd_resp = admin_client_session.post(reverse('update_job', kwargs={'job_id': job.id}), {
        'job_title': 'Senior Data Engineer',
        'company_name': 'DataCorp',
        'job_description': 'Lead ETL architecture.',
        'job_role': 'Data Engineer',
        'required_skills': 'Python, SQL, Airflow',
        'experience_required': '3-5 years',
        'job_location': 'Remote',
        'employment_type': 'Full-Time',
        'salary_package': '1800000',
        'number_of_openings': '1',
        'apply_link': 'https://datacorp.example/apply',
        'job_status': 'Active',
    })
    assert upd_resp.status_code == 302
    job.refresh_from_db()
    assert job.job_title == 'Senior Data Engineer'
    assert job.job_location == 'Remote'

    # Delete
    del_resp = admin_client_session.get(reverse('delete_job', kwargs={'job_id': job.id}))
    assert del_resp.status_code == 302
    assert not JobNotification.objects.filter(id=job.id).exists()


@pytest.mark.jobs
def test_jobseeker_browse_save_apply_and_remove(alice_client_session, alice, sample_jobs):
    py_job = sample_jobs['python']

    # Dashboard & Details
    home_resp = alice_client_session.get(reverse('jobseeker_home', kwargs={'username': alice.username}))
    assert home_resp.status_code == 200
    assert b'Python Backend Developer' in home_resp.content

    details_resp = alice_client_session.get(
        reverse('job_details', kwargs={'job_id': py_job.id, 'username': alice.username})
    )
    assert details_resp.status_code == 200
    assert b'Wipro' in details_resp.content

    # Save job
    save_resp = alice_client_session.get(
        reverse('save_job', kwargs={'job_id': py_job.id, 'username': alice.username})
    )
    assert save_resp.status_code == 302
    saved = SavedJob.objects.get(customer=alice, job=py_job)

    # Application history lists saved entry
    hist_resp = alice_client_session.get(
        reverse('application_history', kwargs={'username': alice.username})
    )
    assert hist_resp.status_code == 200
    assert b'Python Backend Developer' in hist_resp.content

    # Duplicate apply blocked
    dup_resp = alice_client_session.get(
        reverse('apply_job', kwargs={'job_id': py_job.id, 'username': alice.username})
    )
    assert dup_resp.status_code == 200
    assert b'already applied' in dup_resp.content

    # Remove saved job
    rem_resp = alice_client_session.get(
        reverse('remove_saved_job', kwargs={'saved_id': saved.id, 'username': alice.username})
    )
    assert rem_resp.status_code == 302
    assert not SavedJob.objects.filter(id=saved.id).exists()


@pytest.mark.chatbot
@pytest.mark.rbac
@pytest.mark.parametrize(
    'question',
    [
        'How many applications have been received?',
        'Which jobs have received the most applications?',
        'Show jobs that have no applications.',
        'What is bob password?',
    ],
)
def test_chatbot_blocks_admin_and_sensitive_queries_for_jobseeker(
    alice_client_session, sample_jobs, question
):
    resp = alice_client_session.post(
        reverse('chatbot_message'),
        data=json.dumps({'message': question, 'role': 'admin'}),
        content_type='application/json',
    )
    assert resp.status_code == 403


@pytest.mark.chatbot
@pytest.mark.rbac
def test_chatbot_admin_receives_live_analytics_without_passwords(
    admin_client_session, alice_with_application, bob_with_application, sample_jobs
):
    with patch('delivery.ai.retriever.search_similar_jobs', return_value=[]), patch(
        'delivery.ai.service.generate_chat_completion', return_value='2 active jobs found.'
    ) as mock_llm:
        resp = admin_client_session.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'How many applications have been received?'}),
            content_type='application/json',
        )
    assert resp.status_code == 200
    sent_context = mock_llm.call_args.kwargs['messages'][-1]['content']
    assert 'Total Jobs Posted: 2' in sent_context
    assert 'Total Unique Job Applications (deduplicated across AppliedJob & SavedJob): 2' in sent_context
    assert 'alice_password' not in sent_context
    assert 'bob_password' not in sent_context
    assert 'admin_password' not in sent_context


@pytest.mark.chatbot
def test_chatbot_widget_rendered_on_authenticated_pages(alice_client_session, admin_client_session, alice):
    user_page = alice_client_session.get(reverse('jobseeker_home', kwargs={'username': alice.username}))
    assert b'jobify-chatbot-root' in user_page.content
    assert b'Jobify AI Assistant' in user_page.content

    admin_page = admin_client_session.get(reverse('admin_home'))
    assert b'jobify-chatbot-root' in admin_page.content
