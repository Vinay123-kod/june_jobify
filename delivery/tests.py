from io import StringIO
import json
from unittest.mock import MagicMock, patch
from urllib.error import URLError

# pyrefly: ignore[missing-import]
from django.core.cache import cache
# pyrefly: ignore[missing-import]
from django.core.management import call_command
# pyrefly: ignore[missing-import]
from django.test import Client, TestCase, override_settings
# pyrefly: ignore[missing-import]
from django.urls import reverse

# pyrefly: ignore[missing-import]
from delivery.models import Customer, JobNotification, SavedJob
# pyrefly: ignore[missing-import]
from delivery.services.arbeitnow import (
    fetch_arbeitnow_jobs,
    filter_arbeitnow_jobs,
    import_arbeitnow_job,
    map_employment_type,
    normalize_arbeitnow_job,
    strip_html,
)


SAMPLE_API_PAYLOAD = {
    'data': [
        {
            'slug': 'senior-python-engineer-berlin-101',
            'company_name': 'BerlinTech GmbH',
            'title': 'Senior Python Engineer',
            'description': '<p>Build <strong>Django</strong> APIs.</p><ul><li>Python</li><li>SQL</li></ul>',
            'remote': True,
            'url': 'https://www.arbeitnow.com/jobs/companies/berlintech/senior-python-engineer-berlin-101',
            'tags': ['Engineering', 'Python', 'Django'],
            'job_types': ['Full-time'],
            'location': 'Berlin',
            'created_at': 1700000000,
        },
        {
            'slug': 'frontend-intern-munich-202',
            'company_name': 'DesignLab AG',
            'title': 'Frontend Engineering Intern',
            'description': '<p>Work on React interfaces &amp; design systems.</p>',
            'remote': False,
            'url': 'https://www.arbeitnow.com/jobs/companies/designlab/frontend-intern-munich-202',
            'tags': ['Frontend', 'React'],
            'job_types': ['Working student', 'Internship'],
            'location': 'Munich',
            'created_at': 1700003600,
        },
    ],
    'links': {
        'first': 'https://www.arbeitnow.com/api/job-board-api?page=1',
        'last': None,
        'prev': None,
        'next': 'https://www.arbeitnow.com/api/job-board-api?page=2',
    },
    'meta': {
        'current_page': 1,
        'from': 1,
        'to': 2,
        'per_page': 300,
        'path': 'https://www.arbeitnow.com/api/job-board-api',
    },
}


def _mock_urlopen(payload):
    body = json.dumps(payload).encode('utf-8')
    response = MagicMock()
    response.read.return_value = body
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    return response


@override_settings(CHROMA_AUTO_SYNC=False)
class ArbeitnowServiceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_strip_html_removes_tags_and_unescapes_entities(self):
        raw = '<p>Hello &amp; welcome!</p><ul><li>One</li><li>Two</li></ul><script>alert(1)</script>'
        cleaned = strip_html(raw)
        self.assertIn('Hello & welcome!', cleaned)
        self.assertIn('- One', cleaned)
        self.assertIn('- Two', cleaned)
        self.assertNotIn('<', cleaned)
        self.assertNotIn('alert(1)', cleaned)

    def test_map_employment_type(self):
        self.assertEqual(map_employment_type(['Full-time']), 'Full-Time')
        self.assertEqual(map_employment_type(['Part-time']), 'Part-Time')
        self.assertEqual(map_employment_type(['Teilzeit']), 'Part-Time')
        self.assertEqual(map_employment_type(['Working student']), 'Internship')
        self.assertEqual(map_employment_type(['Internship']), 'Internship')
        self.assertEqual(map_employment_type([]), 'Full-Time')

    def test_normalize_arbeitnow_job(self):
        normalized = normalize_arbeitnow_job(SAMPLE_API_PAYLOAD['data'][0])
        self.assertEqual(normalized['external_id'], 'arbeitnow:senior-python-engineer-berlin-101')
        self.assertEqual(normalized['location'], 'Berlin (Remote)')
        self.assertEqual(normalized['employment_type'], 'Full-Time')
        self.assertEqual(normalized['skills'], 'Engineering, Python, Django')
        self.assertEqual(normalized['role'], 'Engineering')
        self.assertIsNotNone(normalized['created_at'])
        self.assertNotIn('<p>', normalized['description'])

    @patch('delivery.services.arbeitnow.urlopen')
    def test_fetch_caches_response(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)

        first = fetch_arbeitnow_jobs(page=1, use_cache=True)
        second = fetch_arbeitnow_jobs(page=1, use_cache=True)

        self.assertIsNone(first['error'])
        self.assertEqual(len(first['jobs']), 2)
        self.assertFalse(first['from_cache'])
        self.assertTrue(second['from_cache'])
        self.assertEqual(mock_open.call_count, 1)

    @patch('delivery.services.arbeitnow.urlopen')
    def test_fetch_handles_network_error_gracefully(self, mock_open):
        mock_open.side_effect = URLError('offline')

        result = fetch_arbeitnow_jobs(page=1, use_cache=False)

        self.assertEqual(result['jobs'], [])
        self.assertIsNotNone(result['error'])

    def test_filter_arbeitnow_jobs(self):
        jobs = [normalize_arbeitnow_job(item) for item in SAMPLE_API_PAYLOAD['data']]

        self.assertEqual(len(filter_arbeitnow_jobs(jobs, q='python')), 1)
        self.assertEqual(len(filter_arbeitnow_jobs(jobs, location='munich')), 1)
        self.assertEqual(len(filter_arbeitnow_jobs(jobs, remote_only=True)), 1)
        self.assertEqual(len(filter_arbeitnow_jobs(jobs, skills='react')), 1)
        self.assertEqual(len(filter_arbeitnow_jobs(jobs, employment_type='Internship')), 1)

    def test_import_arbeitnow_job_upserts_without_duplicates(self):
        job_data = normalize_arbeitnow_job(SAMPLE_API_PAYLOAD['data'][0])

        obj1, created1 = import_arbeitnow_job(job_data)
        self.assertTrue(created1)
        self.assertEqual(obj1.source, 'arbeitnow')
        self.assertEqual(JobNotification.objects.count(), 1)

        job_data['title'] = 'Staff Python Engineer'
        obj2, created2 = import_arbeitnow_job(job_data)
        self.assertFalse(created2)
        self.assertEqual(obj1.id, obj2.id)
        self.assertEqual(obj2.job_title, 'Staff Python Engineer')
        self.assertEqual(JobNotification.objects.count(), 1)


@override_settings(CHROMA_AUTO_SYNC=False)
class ArbeitnowViewsAndCommandTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.customer = Customer.objects.create(
            username='alice',
            password='secret',
            email='alice@example.com',
            mobile='1234567890',
            address='Berlin',
        )

    @patch('delivery.services.arbeitnow.urlopen')
    def test_external_jobs_view_renders_and_filters(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)

        url = reverse('external_jobs', kwargs={'username': 'alice'})
        response = self.client.get(url, {'remote': '1'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Senior Python Engineer')
        self.assertNotContains(response, 'Frontend Engineering Intern')
        self.assertContains(response, 'Next Page')

    @patch('delivery.services.arbeitnow.urlopen')
    def test_import_external_job_and_save(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)

        url = reverse('import_external_job', kwargs={'username': 'alice'})
        response = self.client.post(url, {
            'slug': 'senior-python-engineer-berlin-101',
            'page': 1,
            'action': 'save',
        })

        self.assertRedirects(response, reverse('saved_jobs', kwargs={'username': 'alice'}))
        self.assertEqual(JobNotification.objects.filter(source='arbeitnow').count(), 1)
        self.assertEqual(SavedJob.objects.filter(customer=self.customer).count(), 1)

    @patch('delivery.services.arbeitnow.urlopen')
    def test_api_arbeitnow_jobs_json_endpoint(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)

        response = self.client.get(reverse('api_arbeitnow_jobs'), {'q': 'react'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['jobs'][0]['slug'], 'frontend-intern-munich-202')

    @patch('delivery.services.arbeitnow.urlopen')
    def test_admin_sync_arbeitnow_view(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)

        response = self.client.post(reverse('admin_sync_arbeitnow'), {'pages': 1, 'limit': 10})

        self.assertRedirects(response, reverse('show_job'))
        self.assertEqual(JobNotification.objects.filter(source='arbeitnow').count(), 2)

    @patch('delivery.services.arbeitnow.urlopen')
    def test_sync_arbeitnow_management_command(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)
        out = StringIO()

        call_command('sync_arbeitnow', '--pages', '1', '--limit', '10', stdout=out)

        self.assertEqual(JobNotification.objects.filter(source='arbeitnow').count(), 2)
        self.assertIn('2 created', out.getvalue())

    @patch('delivery.services.arbeitnow.urlopen')
    def test_jobseeker_home_route_works(self, mock_open):
        mock_open.return_value = _mock_urlopen(SAMPLE_API_PAYLOAD)
        response = self.client.get(reverse('jobseeker_home', kwargs={'username': 'alice'}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'LIVE ARBEITNOW JOBS')
