"""Management command to sync job postings from the Arbeitnow public API."""

# pyrefly: ignore[missing-import]
from django.core.management.base import BaseCommand, CommandError

# pyrefly: ignore[missing-import]
from delivery.services.arbeitnow import sync_arbeitnow_jobs


class Command(BaseCommand):
    help = 'Fetch and upsert job notifications from the Arbeitnow public job board API.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--pages',
            type=int,
            default=1,
            help='Maximum number of Arbeitnow API pages to fetch (default: 1).',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=50,
            help='Maximum number of jobs to import/update (default: 50).',
        )
        parser.add_argument(
            '--visa-sponsorship',
            action='store_true',
            help='Only fetch jobs that offer visa sponsorship.',
        )

    def handle(self, *args, **options):
        pages = max(1, options['pages'])
        limit = max(1, options['limit'])
        visa = True if options['visa_sponsorship'] else None

        self.stdout.write(
            f'Syncing up to {limit} jobs across {pages} page(s) from Arbeitnow...'
        )
        summary = sync_arbeitnow_jobs(
            pages=pages,
            limit=limit,
            visa_sponsorship=visa,
            use_cache=False,
        )

        if summary['error'] and summary['total'] == 0:
            raise CommandError(summary['error'])

        msg = (
            f"Synced {summary['total']} job(s): "
            f"{summary['created']} created, {summary['updated']} updated."
        )
        if summary['error']:
            self.stdout.write(self.style.WARNING(f"{msg} Warning: {summary['error']}"))
        else:
            self.stdout.write(self.style.SUCCESS(msg))
