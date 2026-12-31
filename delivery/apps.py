# pyrefly: ignore[missing-import]
from django.apps import AppConfig


class DeliveryConfig(AppConfig):
    name = 'delivery'

    def ready(self):
        # Connect JobNotification <-> ChromaDB synchronization signals
        from . import signals  # noqa: F401
