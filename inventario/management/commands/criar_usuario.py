from getpass import getpass

from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from inventario import perfis

PERFIS = {"consulta": perfis.CONSULTA, "operador": perfis.OPERADOR_ESTOQUE,
          "administrador": perfis.ADMINISTRADOR}


class Command(BaseCommand):
    help = "Cria um usuário com perfil consulta, operador (de estoque) ou administrador."

    def add_arguments(self, parser):
        parser.add_argument("usuario")
        parser.add_argument("--perfil", choices=list(PERFIS), default="consulta")

    def handle(self, *args, usuario, perfil, **options):
        if User.objects.filter(username=usuario).exists():
            raise CommandError("Usuário já existe.")
        senha = getpass("Senha: ")
        if senha != getpass("Repita a senha: "):
            raise CommandError("As senhas não conferem.")
        try:
            validate_password(senha, User(username=usuario))
        except ValidationError as e:
            raise CommandError(" ".join(e.messages))
        perfis.configurar()
        novo = User.objects.create_user(usuario, password=senha)
        novo.groups.add(Group.objects.get(name=PERFIS[perfil]))
        self.stdout.write(f"Usuário {usuario} criado com perfil {perfil}.")
