from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from api.autenticacao import PERMISSOES
from api.models import TokenApi


class Command(BaseCommand):
    help = "Cria um token de API (app desktop) para um usuário. O token é mostrado uma única vez."

    def add_arguments(self, parser):
        parser.add_argument("usuario")
        parser.add_argument("--nome", default="app desktop", help="Onde o token será usado.")

    def handle(self, *args, usuario, nome, **options):
        u = User.objects.filter(username=usuario).first()
        if not u:
            raise CommandError("Usuário não existe. Crie com: python manage.py criar_usuario <nome>")
        if not u.has_perms(PERMISSOES):
            raise CommandError("O usuário precisa do perfil Consulta (ou Administrador).")
        _, token = TokenApi.criar(u, nome)
        self.stdout.write(f"Token para {usuario} ({nome}). Copie agora, ele não será mostrado de novo:\n{token}")
