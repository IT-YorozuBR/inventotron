"""Autenticação da API por token (cabeçalho "Authorization: Bearer <token>")."""
from datetime import timedelta
from functools import wraps

from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.gzip import gzip_page
from django.views.decorators.http import require_safe

from .models import TokenApi, hash_de

# O que o perfil Consulta já vê no site.
PERMISSOES = ["inventario.view_pessoa", "inventario.view_equipamento", "inventario.view_setor",
              "inventario.view_vinculo", "inventario.view_manutencao", "inventario.view_historicouso",
              "inventario.view_statusrede"]
# Gravar o último uso a cada requisição seria uma escrita por sincronização; basta saber o dia.
INTERVALO_ULTIMO_USO = timedelta(minutes=10)


def erro(status, mensagem):
    resposta = JsonResponse({"erro": mensagem}, status=status)
    if status == 401:
        resposta["WWW-Authenticate"] = 'Bearer realm="inventario"'
    return resposta


def _token(request):
    tipo, _, valor = request.headers.get("Authorization", "").partition(" ")
    return valor.strip() if tipo.lower() == "bearer" else ""


def com_token(view):
    """Exige token válido de usuário ativo com permissão de consulta. Responde comprimido (gzip)."""

    @wraps(view)
    def interna(request, *args, **kwargs):
        token = _token(request)
        if not token:
            return erro(401, "Informe o token: Authorization: Bearer <token>.")
        registro = TokenApi.objects.select_related("usuario").filter(hash=hash_de(token), ativo=True).first()
        if not registro or not registro.usuario.is_active:
            return erro(401, "Token inválido ou revogado.")
        if not registro.usuario.has_perms(PERMISSOES):
            return erro(403, "O usuário do token não tem o perfil Consulta.")
        agora = timezone.now()
        if not registro.ultimo_uso or agora - registro.ultimo_uso > INTERVALO_ULTIMO_USO:
            TokenApi.objects.filter(pk=registro.pk).update(ultimo_uso=agora)
        request.user = registro.usuario
        request.token_api = registro
        resposta = view(request, *args, **kwargs)
        resposta["Cache-Control"] = "private, no-cache"
        return resposta

    # login_not_required por fora: é o atributo que o LoginRequiredMiddleware lê.
    return login_not_required(gzip_page(require_safe(interna)))
