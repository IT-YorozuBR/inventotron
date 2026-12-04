"""Mantém o índice de busca atualizado em edições manuais (admin e telas)."""
import threading
from contextlib import contextmanager

from django.contrib.auth.models import User
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete
from django.dispatch import receiver

from .models import ApelidoPessoa, Equipamento, Manutencao, Pessoa, Setor, Vinculo

_estado = threading.local()
INDEXADOS = (Pessoa, Equipamento, Setor, Manutencao)
LIGACOES = (Vinculo, ApelidoPessoa)


@contextmanager
def sem_indexacao():
    """A importação reindexa tudo no final."""
    anterior = getattr(_estado, "desligado", False)
    _estado.desligado = True
    try:
        yield
    finally:
        _estado.desligado = anterior


def _ligado():
    return not getattr(_estado, "desligado", False)


def _relacionados(obj):
    if isinstance(obj, Pessoa):
        return [obj, *obj.equipamentos.all()]
    if isinstance(obj, Equipamento):
        return [obj, *obj.pessoas.all(), *obj.manutencoes.all()]
    if isinstance(obj, Setor):
        return [obj, *obj.pessoas.all(), *obj.equipamentos.all()]
    if isinstance(obj, Vinculo):
        return [*Pessoa.objects.filter(pk=obj.pessoa_id), *Equipamento.objects.filter(pk=obj.equipamento_id)]
    if isinstance(obj, ApelidoPessoa):
        return list(Pessoa.objects.filter(pk=obj.pessoa_id))
    return [obj]


@receiver(post_save)
def ao_salvar(sender, instance, **kwargs):
    from . import busca

    if _ligado() and sender in INDEXADOS + LIGACOES:
        for obj in _relacionados(instance):
            busca.reindexar(obj)


@receiver(pre_delete)
def antes_de_excluir(sender, instance, **kwargs):
    if _ligado() and sender in INDEXADOS:
        instance._excluido = (instance.pk, _relacionados(instance)[1:])


@receiver(post_delete)
def ao_excluir(sender, instance, **kwargs):
    from . import busca

    if not _ligado():
        return
    if sender in INDEXADOS and hasattr(instance, "_excluido"):
        pk, afetados = instance._excluido
        busca.remover(busca.tipo_de(instance), pk)
        for obj in afetados:
            if obj.pk:
                busca.reindexar(obj)
    elif sender in LIGACOES:
        for obj in _relacionados(instance):
            busca.reindexar(obj)


@receiver(m2m_changed, sender=User.groups.through)
def administrador_acessa_o_admin(sender, instance, action, reverse, **kwargs):
    """Quem entra no grupo Administrador passa a acessar o Django Admin."""
    from .perfis import ADMINISTRADOR

    if action == "post_add" and not reverse and not instance.is_staff:
        if instance.groups.filter(name=ADMINISTRADOR).exists():
            instance.is_staff = True
            instance.save(update_fields=["is_staff"])
