from django.core.management.base import BaseCommand

from inventario import busca


class Command(BaseCommand):
    help = "Reconstrói o índice de busca."

    def handle(self, *args, **options):
        busca.reindexar_tudo()
        self.stdout.write("Índice reconstruído.")
