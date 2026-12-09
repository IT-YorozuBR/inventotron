"""Histórico de uso das máquinas, registrado a partir dos vínculos máquina–pessoa.

Todo caminho que muda um vínculo (tela, Admin, importação, pendências) passa por
create/save/delete de Vinculo, então os sinais abaixo cobrem todos. A prévia da
importação roda numa transação desfeita: o que ela registra também é desfeito.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone

from .models import HistoricoUso, Origem, Vinculo

_usuario = ContextVar("historico_usuario", default=None)
_importacao = ContextVar("historico_importacao", default=None)


class UsuarioAtualMiddleware:
    """Guarda quem está logado para registrar quem alterou o vínculo."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
        marca = _usuario.set(usuario)
        try:
            return self.get_response(request)
        finally:
            _usuario.reset(marca)


@contextmanager
def na_importacao(importacao):
    marca = _importacao.set(importacao)
    try:
        yield
    finally:
        _importacao.reset(marca)


def _abrir(equipamento_id, pessoa, inicio_desconhecido=False):
    importacao = _importacao.get()
    HistoricoUso.objects.get_or_create(
        equipamento_id=equipamento_id, pessoa=pessoa, fim=None,
        defaults={"pessoa_nome": pessoa.nome, "inicio": timezone.now(), "inicio_desconhecido": inicio_desconhecido,
                  "origem": Origem.PLANILHA if importacao else Origem.MANUAL, "importacao": importacao,
                  "usuario": _usuario.get()})


def _fechar(equipamento_id, pessoa_id):
    HistoricoUso.objects.filter(equipamento_id=equipamento_id, pessoa_id=pessoa_id, fim=None).update(
        fim=timezone.now())


@receiver(pre_save, sender=Vinculo)
def _antes_de_salvar(sender, instance, raw=False, **kwargs):
    instance._anterior = None
    if instance.pk and not raw:
        instance._anterior = (Vinculo.objects.filter(pk=instance.pk)
                              .values_list("equipamento_id", "pessoa_id").first())


@receiver(post_save, sender=Vinculo)
def _vinculo_salvo(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    anterior = getattr(instance, "_anterior", None)
    if anterior and anterior != (instance.equipamento_id, instance.pessoa_id):
        _fechar(*anterior)  # o vínculo passou para outra pessoa (ou máquina)
    if created or (anterior and anterior != (instance.equipamento_id, instance.pessoa_id)):
        _abrir(instance.equipamento_id, instance.pessoa)


@receiver(pre_delete, sender=Vinculo)
def _vinculo_excluido(sender, instance, **kwargs):
    # pre_delete: roda antes de a exclusão de uma pessoa anular o campo pessoa do histórico.
    _fechar(instance.equipamento_id, instance.pessoa_id)
