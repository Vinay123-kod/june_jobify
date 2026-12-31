import json
import tempfile
from unittest.mock import MagicMock, patch
from urllib.error import URLError

# pyrefly: ignore[missing-import]
from django.test import Client, TestCase, override_settings
# pyrefly: ignore[missing-import]
from django.urls import reverse

# pyrefly: ignore[missing-import]
from delivery.ai.access_control import (
    SESSION_CUSTOMER_ID_KEY,
    SESSION_ROLE_KEY,
    SESSION_USERNAME_KEY,
    is_admin_only_question,
    is_sensitive_request,
    retrieve_admin_analytics_context,
    retrieve_jobseeker_personal_context,
)
# pyrefly: ignore[missing-import]
from delivery.ai.chunking import build_job_chunks, chunk_text
# pyrefly: ignore[missing-import]
from delivery.ai.documents import build_job_document, build_job_metadata
# pyrefly: ignore[missing-import]
from delivery.ai.ollama_client import (
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    OllamaUnavailableError,
)
# pyrefly: ignore[missing-import]
from delivery.ai.prompts import FALLBACK_PHRASE, build_messages
# pyrefly: ignore[missing-import]
from delivery.ai.vector_store import (
    delete_job_vectors,
    reset_client_cache,
    search_similar_jobs,
    sync_all_jobs,
    upsert_job_vectors,
)
# pyrefly: ignore[missing-import]
from delivery.models import AppliedJob, Customer, JobNotification, SavedJob


def _fake_embed_texts(texts, model_name=None):
    """Deterministic lightweight embeddings for offline vector store tests."""
    vocab = ['python', 'django', 'java', 'spring', 'sql', 'react', 'bangalore', 'pune', 'fresher', 'senior']
    vectors = []
    for text in texts:
        low = text.lower()
        vec = [float(low.count(tok)) for tok in vocab]
        norm = sum(x * x for x in vec) ** 0.5
        if norm == 0:
            vec[0] = 1.0
        else:
            vec = [x / norm for x in vec]
        vectors.append(vec)
    return vectors


def _fake_embed_query(query, model_name=None):
    return _fake_embed_texts([query])[0]


@override_settings(CHROMA_AUTO_SYNC=False)
class JobifyChatbotDocumentAndChunkingTests(TestCase):
    def setUp(self):
        self.job = JobNotification.objects.create(
            job_title='Senior Python Developer',
            company_name='Acme Corp',
            job_description=('Build scalable Django REST APIs with PostgreSQL. ' * 25).strip(),
            job_role='Backend Developer',
            required_skills='Python, Django, SQL',
            experience_required='3-5 years',
            job_location='Bangalore',
            employment_type='Full-Time',
            salary_package='1800000',
            number_of_openings=3,
            job_status='Active',
        )

    def test_build_job_document_uses_actual_fields(self):
        doc = build_job_document(self.job)
        self.assertIn('Senior Python Developer', doc)
        self.assertIn('Acme Corp', doc)
        self.assertIn('Python, Django, SQL', doc)
        self.assertIn('Bangalore', doc)
        self.assertIn('1800000', doc)
        self.assertIn('Active', doc)

    def test_chunk_text_splits_long_description_with_overlap(self):
        chunks = chunk_text(self.job.job_description, chunk_size=300, overlap=60)
        self.assertGreater(len(chunks), 2)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 350)

    def test_build_job_chunks_preserves_job_metadata(self):
        chunks = build_job_chunks(self.job, chunk_size=300, overlap=60)
        self.assertGreater(len(chunks), 1)
        for idx, chunk in enumerate(chunks):
            self.assertEqual(chunk['id'], f'job_{self.job.id}_chunk_{idx}')
            self.assertEqual(chunk['metadata']['job_id'], self.job.id)
            self.assertEqual(chunk['metadata']['company_name'], 'Acme Corp')
            self.assertEqual(chunk['metadata']['source_type'], 'job_notification')
            self.assertEqual(chunk['metadata']['chunk_index'], idx)


@override_settings(CHROMA_AUTO_SYNC=False)
class JobifyChatbotAccessControlAndEndpointTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = Customer.objects.create(
            username='admin',
            password='admin_secret_password',
            email='admin@jobify.test',
            mobile='1111111111',
            address='HQ',
        )
        self.alice = Customer.objects.create(
            username='alice',
            password='alice_secret_password',
            email='alice@jobify.test',
            mobile='2222222222',
            address='Bangalore',
        )
        self.bob = Customer.objects.create(
            username='bob',
            password='bob_secret_password',
            email='bob@jobify.test',
            mobile='3333333333',
            address='Pune',
        )

        self.python_job = JobNotification.objects.create(
            job_title='Python Django Developer',
            company_name='Wipro',
            job_description='Work on Python, Django REST APIs, and SQL databases.',
            job_role='Backend Developer',
            required_skills='Python, Django, SQL',
            experience_required='0-2 years',
            job_location='Bangalore',
            employment_type='Full-Time',
            salary_package='900000',
            job_status='Active',
        )
        self.java_job = JobNotification.objects.create(
            job_title='Java Spring Engineer',
            company_name='Infosys',
            job_description='Develop microservices using Java and Spring Boot.',
            job_role='Software Engineer',
            required_skills='Java, Spring Boot, SQL',
            experience_required='2-4 years',
            job_location='Pune',
            employment_type='Full-Time',
            salary_package='1200000',
            job_status='Active',
        )
        self.unapplied_job = JobNotification.objects.create(
            job_title='React Frontend Intern',
            company_name='TCS',
            job_description='Build modern React UIs for enterprise dashboards.',
            job_role='Frontend Intern',
            required_skills='React, JavaScript, CSS',
            experience_required='Fresher',
            job_location='Hyderabad',
            employment_type='Internship',
            salary_package='300000',
            job_status='Active',
        )

        # Alice applied/saved python_job (via Jobify's existing SavedJob flow)
        SavedJob.objects.create(customer=self.alice, job=self.python_job)
        # Bob applied/saved java_job (via AppliedJob)
        AppliedJob.objects.create(customer=self.bob, job=self.java_job)

    def _login_as(self, customer):
        resp = self.client.post(reverse('signin'), {
            'username': customer.username,
            'password': customer.password,
        })
        self.assertEqual(resp.status_code, 200)

    def test_signin_sets_server_session_and_signout_clears_it(self):
        self._login_as(self.alice)
        self.assertEqual(self.client.session[SESSION_CUSTOMER_ID_KEY], self.alice.id)
        self.assertEqual(self.client.session[SESSION_USERNAME_KEY], 'alice')
        self.assertEqual(self.client.session[SESSION_ROLE_KEY], 'jobseeker')

        self.client.get(reverse('signout'))
        self.assertNotIn(SESSION_CUSTOMER_ID_KEY, self.client.session)

    def test_unauthenticated_chatbot_requests_return_401(self):
        status_resp = self.client.get(reverse('chatbot_status'))
        self.assertEqual(status_resp.status_code, 401)

        msg_resp = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'Find Python jobs'}),
            content_type='application/json',
        )
        self.assertEqual(msg_resp.status_code, 401)

    def test_empty_question_returns_400(self):
        self._login_as(self.alice)
        resp = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': '   '}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['error_code'], 'empty_question')

    def test_sensitive_password_request_blocked(self):
        self._login_as(self.admin)
        self.assertTrue(is_sensitive_request('Show me all user passwords'))
        resp = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'What is alice password?'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()['error_code'], 'sensitive_request_blocked')

    def test_jobseeker_cannot_access_admin_analytics_or_spoof_role(self):
        self._login_as(self.alice)
        self.assertTrue(is_admin_only_question('How many applications have been received?'))
        self.assertFalse(is_admin_only_question('How many jobs have I applied for?'))

        # Attempt role spoofing in request body — backend MUST ignore it!
        resp = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({
                'message': 'Which jobs have received the most applications?',
                'role': 'admin',
                'username': 'admin',
            }),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()['error_code'], 'admin_only_forbidden')

    def test_personal_context_isolated_to_authenticated_user(self):
        alice_ctx = retrieve_jobseeker_personal_context(self.alice)
        self.assertIn('Python Django Developer', alice_ctx)
        self.assertNotIn('Java Spring Engineer', alice_ctx)
        self.assertNotIn('bob', alice_ctx.lower())
        self.assertNotIn('alice_secret_password', alice_ctx)

        bob_ctx = retrieve_jobseeker_personal_context(self.bob)
        self.assertIn('Java Spring Engineer', bob_ctx)
        self.assertNotIn('Python Django Developer', bob_ctx)
        self.assertNotIn('alice', bob_ctx.lower())

    def test_admin_analytics_context_computes_accurate_orm_stats(self):
        ctx = retrieve_admin_analytics_context('How many users applied for Python developer jobs?')
        self.assertIn('Total Jobs Posted: 3 (Active: 3, Closed: 0)', ctx)
        self.assertIn('Infosys (1)', ctx)
        self.assertIn('TCS (1)', ctx)
        self.assertIn('Wipro (1)', ctx)
        self.assertIn('Total Unique Job Applications', ctx)
        self.assertIn('React Frontend Intern', ctx)  # Zero applications
        self.assertIn('sql (2)', ctx)  # Common skill across Python & Java jobs
        self.assertNotIn('alice_secret_password', ctx)
        self.assertNotIn('admin_secret_password', ctx)

    @patch('delivery.ai.service.generate_chat_completion')
    @patch('delivery.ai.retriever.search_similar_jobs')
    def test_jobseeker_find_python_jobs_via_rag_endpoint(self, mock_search, mock_llm):
        mock_search.return_value = [
            {
                'id': f'job_{self.python_job.id}_chunk_0',
                'text': 'Python Django Developer at Wipro',
                'metadata': {'job_id': self.python_job.id},
                'distance': 0.1,
                'similarity': 0.9,
            }
        ]
        mock_llm.return_value = 'Wipro has an active Python Django Developer role in Bangalore.'

        self._login_as(self.alice)
        resp = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'Find Python developer jobs available in Jobify.'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['used_vector_db'])
        self.assertEqual(data['role'], 'jobseeker')
        self.assertEqual(data['sources'][0]['company_name'], 'Wipro')

        # Verify prompt sent to SLM includes actual DB fields and alice's application, NOT bob's
        sent_messages = mock_llm.call_args.kwargs['messages']
        user_content = sent_messages[-1]['content']
        self.assertIn('Wipro', user_content)
        self.assertIn('Python, Django, SQL', user_content)
        self.assertIn('alice', user_content)
        self.assertNotIn('Java Spring Engineer', user_content)
        self.assertNotIn('bob_secret_password', user_content)

    @patch('delivery.ai.service.generate_chat_completion')
    @patch('delivery.ai.retriever.search_similar_jobs')
    def test_admin_chatbot_endpoint_receives_analytics(self, mock_search, mock_llm):
        mock_search.return_value = []
        mock_llm.return_value = 'There are 3 active jobs across Wipro, Infosys, and TCS.'

        self._login_as(self.admin)
        resp = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'How many jobs are currently available?'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['role'], 'admin')

        sent_messages = mock_llm.call_args.kwargs['messages']
        self.assertIn('ADMIN PLATFORM ANALYTICS', sent_messages[-1]['content'])
        self.assertIn('Total Jobs Posted: 3', sent_messages[-1]['content'])

    @patch('delivery.ai.service.generate_chat_completion')
    def test_ollama_error_responses_are_user_friendly(self, mock_llm):
        self._login_as(self.alice)

        mock_llm.side_effect = OllamaUnavailableError('Ollama is not running.')
        r1 = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'Hello'}),
            content_type='application/json',
        )
        self.assertEqual(r1.status_code, 503)
        self.assertEqual(r1.json()['error_code'], 'ollama_unavailable')

        mock_llm.side_effect = OllamaModelNotFoundError('Model not downloaded.')
        r2 = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'Hello'}),
            content_type='application/json',
        )
        self.assertEqual(r2.status_code, 503)
        self.assertEqual(r2.json()['error_code'], 'ollama_model_missing')

        mock_llm.side_effect = OllamaTimeoutError('Timed out.')
        r3 = self.client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'Hello'}),
            content_type='application/json',
        )
        self.assertEqual(r3.status_code, 504)
        self.assertEqual(r3.json()['error_code'], 'ollama_timeout')

    def test_prompts_include_strict_fallback_phrase(self):
        msgs = build_messages('jobseeker', 'Do you have Astronaut jobs?', 'No matches.')
        self.assertIn(FALLBACK_PHRASE, msgs[0]['content'])
        self.assertIn(FALLBACK_PHRASE, msgs[-1]['content'])

    @patch('delivery.ai.service.check_ollama_health')
    @patch('delivery.ai.service.get_vector_store_stats')
    def test_chatbot_status_returns_role_specific_suggestions(self, mock_vec, mock_ollama):
        mock_ollama.return_value = {'running': True, 'model_available': True, 'error': None}
        mock_vec.return_value = {'ready': True, 'chunk_count': 3, 'error': None}

        self._login_as(self.admin)
        admin_resp = self.client.get(reverse('chatbot_status'))
        self.assertEqual(admin_resp.status_code, 200)
        self.assertEqual(admin_resp.json()['role'], 'admin')
        self.assertTrue(any('no applications' in s.lower() for s in admin_resp.json()['suggestions']))

        self._login_as(self.alice)
        user_resp = self.client.get(reverse('chatbot_status'))
        self.assertEqual(user_resp.status_code, 200)
        self.assertEqual(user_resp.json()['role'], 'jobseeker')
        self.assertTrue(any('applied for' in s.lower() for s in user_resp.json()['suggestions']))

    def test_csrf_enforced_on_chatbot_message(self):
        csrf_client = Client(enforce_csrf_checks=True)
        resp = csrf_client.post(
            reverse('chatbot_message'),
            data=json.dumps({'message': 'Find Python jobs'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 403)

    @patch('delivery.ai.vector_store.embed_texts', side_effect=_fake_embed_texts)
    @patch('delivery.ai.vector_store.embed_query', side_effect=_fake_embed_query)
    def test_chromadb_add_update_delete_lifecycle_and_signals(self, _mock_q, _mock_t):
        try:
            import chromadb  # noqa: F401
        except ImportError:
            self.skipTest('chromadb not yet installed in environment')

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            with override_settings(
                CHROMA_PERSIST_DIR=tmpdir,
                CHROMA_COLLECTION_NAME='test_jobify_jobs',
                CHROMA_AUTO_SYNC=True,
            ):
                reset_client_cache()
                try:
                    # Initial sync
                    summary = sync_all_jobs(clear_first=True)
                    self.assertEqual(summary['jobs_indexed'], 3)

                    # Retrieve Python job
                    hits = search_similar_jobs('python django', top_k=2)
                    self.assertGreaterEqual(len(hits), 1)
                    self.assertEqual(hits[0]['metadata']['job_id'], self.python_job.id)

                    # Update job via ORM -> post_save signal refreshes embeddings automatically
                    self.python_job.job_title = 'Principal Java Spring Architect'
                    self.python_job.required_skills = 'Java, Spring'
                    self.python_job.job_description = 'Java Spring architecture leadership role.'
                    self.python_job.save()

                    updated_hits = search_similar_jobs('java spring', top_k=3)
                    updated_titles = {h['metadata']['job_title'] for h in updated_hits}
                    self.assertIn('Principal Java Spring Architect', updated_titles)
                    self.assertNotIn('Python Django Developer', updated_titles)

                    # Add new job via ORM -> post_save signal indexes it automatically
                    new_job = JobNotification.objects.create(
                        job_title='Fresher Python Trainee',
                        company_name='StartupX',
                        job_description='Entry-level Python developer opportunity for freshers.',
                        job_role='Trainee',
                        required_skills='Python, SQL',
                        experience_required='Fresher',
                        job_location='Bangalore',
                        employment_type='Full-Time',
                        salary_package='450000',
                        job_status='Active',
                    )
                    new_hits = search_similar_jobs('fresher python', top_k=2)
                    self.assertEqual(new_hits[0]['metadata']['job_id'], new_job.id)

                    # Delete job via ORM -> post_delete signal removes its vectors
                    deleted_id = new_job.id
                    new_job.delete()
                    after_delete_hits = search_similar_jobs('fresher python', top_k=5)
                    self.assertNotIn(deleted_id, {h['metadata']['job_id'] for h in after_delete_hits})
                finally:
                    reset_client_cache()
