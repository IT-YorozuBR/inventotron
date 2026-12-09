from django.core.management.base import BaseCommand

from inventario import perfis


class Command(BaseCommand):
    help = "Cria os perfis Consulta, Operador de estoque e Administrador."

    def handle(self, *args, **options):
        perfis.configurar()
        self.stdout.write("Perfis configurados.")
