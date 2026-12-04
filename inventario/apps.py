from django.apps import AppConfig


class InventarioConfig(AppConfig):
    name = "inventario"
    verbose_name = "Inventário"

    def ready(self):
        from . import signals  # noqa: F401
