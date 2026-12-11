"""Tokens de acesso à API somente leitura usada pelo app desktop.

Só o hash SHA-256 do token é guardado: quem lê o banco ou um backup não consegue usá-lo.
O token vale com as permissões do usuário ao qual pertence.
"""
import hashlib
import secrets

from django.conf import settings
from django.db import models

PREFIXO = "itk_"


def gerar():
    return PREFIXO + secrets.token_urlsafe(32)


def hash_de(token):
    return hashlib.sha256(token.encode()).hexdigest()


class TokenApi(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="tokens_api",
                                verbose_name="usuário")
    nome = models.CharField(max_length=80, help_text="Onde o token é usado, ex.: notebook do João.")
    inicio = models.CharField("início do token", max_length=12, editable=False,
                              help_text="Para reconhecer o token sem revelá-lo.")
    hash = models.CharField(max_length=64, unique=True, editable=False)
    ativo = models.BooleanField(default=True, help_text="Desmarque para revogar.")
    criado_em = models.DateTimeField(auto_now_add=True)
    ultimo_uso = models.DateTimeField("último uso", null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-criado_em"]
        verbose_name = "token de API"
        verbose_name_plural = "tokens de API"

    def __str__(self):
        return f"{self.nome} ({self.inicio}…)"

    @classmethod
    def criar(cls, usuario, nome):
        """Retorna (registro, token em texto). O texto não é guardado: mostre-o uma única vez."""
        token = gerar()
        return cls.objects.create(usuario=usuario, nome=nome, inicio=token[:12], hash=hash_de(token)), token
