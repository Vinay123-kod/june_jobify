"""Management command to initialize or synchronize the ChromaDB vector store."""

# pyrefly: ignore[missing-import]
from django.core.management.base import BaseCommand, CommandError

# pyrefly: ignore[missing-import]
from delivery.ai.embeddings import EmbeddingModelError
# pyrefly: ignore[missing-import]
from delivery.ai.vector_store import VectorStoreError, get_vector_store_stats, sync_all_jobs


class Command(BaseCommand):
    help = 'Synchronize Jobify JobNotification records into the persistent ChromaDB vector database.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Delete and rebuild the ChromaDB collection from scratch.',
        )
        parser.add_argument(
            '--stats',
            action='store_true',
            help='Display current ChromaDB collection statistics without modifying vectors.',
        )

    def handle(self, *args, **options):
        if options['stats']:
            stats = get_vector_store_stats()
            if not stats['ready']:
                raise CommandError(stats['error'] or 'ChromaDB is not ready.')
            self.stdout.write(
                f"Collection: {stats['collection']}\n"
                f"Persist dir: {stats['persist_dir']}\n"
                f"Indexed chunks: {stats['chunk_count']}"
            )
            return

        clear_first = bool(options['clear'])
        action_label = 'Rebuilding' if clear_first else 'Synchronizing'
        self.stdout.write(f'{action_label} ChromaDB vector store from Jobify database...')

        try:
            summary = sync_all_jobs(clear_first=clear_first)
        except (VectorStoreError, EmbeddingModelError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Sync complete: {summary['jobs_indexed']} job(s) indexed, "
                f"{summary['chunks_indexed']} chunk(s) stored, "
                f"{summary['chunks_pruned']} orphaned chunk(s) pruned."
            )
        )
