"""Registro de movimentações. Única porta de escrita do estoque.

Cada função roda numa transação e trava (select_for_update) as linhas dos itens envolvidos
antes de conferir o saldo: duas entregas simultâneas do último item ficam em fila e a segunda
é recusada.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from . import saldos
from .models import Documento, Item, Local, Movimentacao, Unidade

Tipo = Documento.Tipo


class MovimentacaoInvalida(ValidationError):
    pass


@dataclass
class Linha:
    item: Item
    quantidade: int = 1
    unidade: Unidade | None = None  # itens serializados (exceto na entrada)
    numero_serie: str = ""  # entrada de item serializado
    patrimonio: str = ""
    custo_unitario: Decimal | None = None  # opcional
    origem: Local | None = None  # devolução/transferência/baixa: substitui a origem do lançamento
    estado: str = ""  # devolução: substitui o estado do lançamento


# ----- utilitários -----

def _exigir(usuario, permissao):
    if not usuario.has_perm(f"estoque.{permissao}"):
        raise PermissionDenied


def _data(data):
    data = data or timezone.localdate()
    if data > timezone.localdate():
        raise MovimentacaoInvalida("A data não pode ser futura.")
    return data


def _travar(itens):
    """Trava os itens em ordem de id (evita deadlock) e devolve {id: Item} atualizados."""
    ids = sorted({i.pk for i in itens})
    return {i.pk: i for i in Item.objects.select_for_update().filter(pk__in=ids).order_by("pk")}


def _conferir_linha(linha, travados, entrada=False):
    item = travados[linha.item.pk]
    if linha.quantidade is None or linha.quantidade <= 0:
        raise MovimentacaoInvalida(f"{item}: a quantidade deve ser maior que zero.")
    if item.serializado:
        if linha.quantidade != 1:
            raise MovimentacaoInvalida(f"{item}: item individual, informe uma unidade por linha.")
        if entrada and not (linha.numero_serie.strip() or linha.patrimonio.strip()):
            raise MovimentacaoInvalida(f"{item}: informe o número de série ou o patrimônio.")
        if not entrada and linha.unidade is None:
            raise MovimentacaoInvalida(f"{item}: escolha a unidade (número de série ou patrimônio).")
        if linha.unidade is not None and linha.unidade.item_id != item.pk:
            raise MovimentacaoInvalida(f"A unidade {linha.unidade.identificacao()} não é de {item}.")
    elif linha.unidade is not None or linha.numero_serie or linha.patrimonio:
        raise MovimentacaoInvalida(f"{item}: item controlado por quantidade não tem número de série.")
    if linha.custo_unitario is not None and linha.custo_unitario < 0:
        raise MovimentacaoInvalida(f"{item}: o custo não pode ser negativo.")
    return item


def _mover(documento, item, linha, origem, destino, estado="", estorno_de=None):
    """Grava uma movimentação depois de conferir que a origem tem a quantidade."""
    unidade = linha.unidade
    if unidade is not None:
        unidade = Unidade.objects.select_for_update().get(pk=unidade.pk)
        if unidade.local_id != origem.pk:
            raise MovimentacaoInvalida(
                f"{item} {unidade.identificacao()} está em “{unidade.local}”, não em “{origem}”.")
    elif origem.tipo != Local.Tipo.EXTERNO:
        disponivel = saldos.saldo(item, origem)
        if disponivel < linha.quantidade:
            onde = "em estoque" if origem.tipo == Local.Tipo.ESTOQUE else f"em “{origem}”"
            raise MovimentacaoInvalida(
                f"Saldo insuficiente de {item}: há {max(disponivel, 0)} {item.get_unidade_display()}(s) {onde}"
                f" e foram pedidos {linha.quantidade}.")
    mov = Movimentacao.objects.create(
        documento=documento, item=item, unidade=unidade, quantidade=linha.quantidade, origem=origem,
        destino=destino, custo_unitario=linha.custo_unitario, estado=estado, estorno_de=estorno_de)
    if unidade is not None:
        unidade.local = destino
        unidade.save(update_fields=["local"])
    return mov


def _documento(tipo, usuario, data, **campos):
    return Documento.objects.create(tipo=tipo, data=_data(data), registrado_por=usuario, **campos)


def _sem_linhas(linhas):
    if not linhas:
        raise MovimentacaoInvalida("Informe ao menos um item.")


# ----- lançamentos -----

@transaction.atomic
def entrada(usuario, linhas, *, data=None, fornecedor="", nota_fiscal="", anexo=None, observacao="",
            saldo_inicial=False):
    """Compra/recebimento (ou saldo inicial). Itens serializados: uma linha por unidade."""
    _exigir(usuario, "importar_estoque" if saldo_inicial else "registrar")
    _sem_linhas(linhas)
    travados = _travar(l.item for l in linhas)
    doc = _documento(Tipo.SALDO_INICIAL if saldo_inicial else Tipo.ENTRADA, usuario, data,
                     fornecedor=fornecedor.strip(), nota_fiscal=nota_fiscal.strip(), anexo=anexo or "",
                     observacao=observacao.strip())
    externo, estoque = Local.externo(), Local.estoque()
    for linha in linhas:
        item = _conferir_linha(linha, travados, entrada=True)
        if not item.ativo:
            raise MovimentacaoInvalida(f"{item} está inativo.")
        if item.serializado:
            unidade = _unidade_para_entrada(item, linha.numero_serie, linha.patrimonio, externo)
            linha = Linha(item=item, unidade=unidade, custo_unitario=linha.custo_unitario)
        _mover(doc, item, linha, externo, estoque)
    return doc


def _unidade_para_entrada(item, numero_serie, patrimonio, externo):
    """Cria a unidade ou, se ela já saiu do estoque antes (baixa, devolução ao fornecedor), a reaproveita."""
    numero_serie, patrimonio = numero_serie.strip().upper(), patrimonio.strip().upper()
    por_serie = Unidade.objects.filter(item=item, numero_serie=numero_serie).first() if numero_serie else None
    por_patrimonio = Unidade.objects.filter(patrimonio=patrimonio).first() if patrimonio else None
    if por_serie and por_patrimonio and por_serie.pk != por_patrimonio.pk:
        raise MovimentacaoInvalida(f"O número de série {numero_serie} e o patrimônio {patrimonio} "
                                   "pertencem a unidades diferentes.")
    existente = por_serie or por_patrimonio
    if existente is None:
        return Unidade.objects.create(item=item, numero_serie=numero_serie, patrimonio=patrimonio, local=externo)
    if existente.item_id != item.pk:
        raise MovimentacaoInvalida(f"O patrimônio {patrimonio} já é de {existente.item}.")
    if existente.local_id != externo.pk:
        raise MovimentacaoInvalida(f"{existente} já está cadastrado ({existente.local}).")
    if patrimonio and not existente.patrimonio:
        existente.patrimonio = patrimonio
        existente.save(update_fields=["patrimonio"])
    return existente


@transaction.atomic
def entrega(usuario, destino, linhas, *, data=None, motivo="", observacao="", entregue_por=None):
    """Saída do estoque para uma pessoa/setor/máquina (destino = Local.posse(...))."""
    _exigir(usuario, "registrar")
    _sem_linhas(linhas)
    if destino.tipo != Local.Tipo.POSSE:
        raise MovimentacaoInvalida("Escolha a pessoa, o setor ou a máquina que recebe.")
    travados = _travar(l.item for l in linhas)
    doc = _documento(Tipo.ENTREGA, usuario, data, motivo=motivo.strip(), observacao=observacao.strip(),
                     entregue_por=entregue_por or usuario)
    estoque = Local.estoque()
    for linha in linhas:
        item = _conferir_linha(linha, travados)
        if not item.ativo:
            raise MovimentacaoInvalida(f"{item} está inativo.")
        _mover(doc, item, linha, estoque, destino)
    return doc


@transaction.atomic
def devolucao(usuario, origem, linhas, *, estado=Movimentacao.Estado.BOM, data=None, observacao=""):
    """Volta ao estoque (bom) ou ao local "com defeito", fora do saldo disponível.
    Cada linha pode ter origem e estado próprios (Linha.origem, Linha.estado)."""
    _exigir(usuario, "registrar")
    _sem_linhas(linhas)
    travados = _travar(l.item for l in linhas)
    doc = _documento(Tipo.DEVOLUCAO, usuario, data, observacao=observacao.strip())
    estoque, defeito = Local.estoque(), Local.defeito()
    for linha in linhas:
        de, como = linha.origem or origem, linha.estado or estado
        if de is None or de.tipo != Local.Tipo.POSSE:
            raise MovimentacaoInvalida("A devolução parte de uma pessoa, setor ou máquina.")
        if como not in Movimentacao.Estado.values:
            raise MovimentacaoInvalida("Informe o estado do item devolvido.")
        destino = estoque if como == Movimentacao.Estado.BOM else defeito
        _mover(doc, _conferir_linha(linha, travados), linha, de, destino, estado=como)
    return doc


@transaction.atomic
def transferencia(usuario, origem, destino, linhas, *, data=None, motivo="", observacao=""):
    """Passa de uma pessoa/setor/máquina para outra sem voltar ao estoque."""
    _exigir(usuario, "registrar")
    _sem_linhas(linhas)
    if destino.tipo != Local.Tipo.POSSE:
        raise MovimentacaoInvalida("Escolha a pessoa, o setor ou a máquina que recebe.")
    travados = _travar(l.item for l in linhas)
    doc = _documento(Tipo.TRANSFERENCIA, usuario, data, motivo=motivo.strip(), observacao=observacao.strip())
    for linha in linhas:
        de = linha.origem or origem
        if de is None or de.tipo != Local.Tipo.POSSE:
            raise MovimentacaoInvalida("A transferência é entre pessoas, setores ou máquinas.")
        if de.pk == destino.pk:
            raise MovimentacaoInvalida(f"{linha.item} já está com “{destino}”.")
        _mover(doc, _conferir_linha(linha, travados), linha, de, destino)
    return doc


@transaction.atomic
def baixa(usuario, origem, linhas, *, motivo, data=None, observacao=""):
    """Descarte, perda ou furto. Sai do estoque, do local "com defeito" ou de quem está com o item."""
    _exigir(usuario, "baixar")
    _sem_linhas(linhas)
    if not motivo.strip():
        raise MovimentacaoInvalida("Informe o motivo da baixa.")
    travados = _travar(l.item for l in linhas)
    doc = _documento(Tipo.BAIXA, usuario, data, motivo=motivo.strip(), observacao=observacao.strip())
    externo = Local.externo()
    for linha in linhas:
        de = linha.origem or origem
        if de is None or de.tipo == Local.Tipo.EXTERNO:
            raise MovimentacaoInvalida("Escolha de onde o item sai.")
        _mover(doc, _conferir_linha(linha, travados), linha, de, externo)
    return doc


@transaction.atomic
def ajuste(usuario, item, contado, *, justificativa, data=None):
    """Corrige o saldo em estoque para a quantidade contada. Só para itens por quantidade
    (unidade individual que sumiu sai por baixa; a que apareceu entra por entrada)."""
    _exigir(usuario, "ajustar")
    if not justificativa.strip():
        raise MovimentacaoInvalida("Informe a justificativa do ajuste.")
    item = _travar([item])[item.pk]
    if item.serializado:
        raise MovimentacaoInvalida(
            f"{item} é controlado por unidade: registre uma entrada (unidade encontrada) ou uma baixa (perdida).")
    if contado is None or contado < 0:
        raise MovimentacaoInvalida("A quantidade contada não pode ser negativa.")
    estoque, externo = Local.estoque(), Local.externo()
    diferenca = contado - saldos.saldo(item, estoque)
    if diferenca == 0:
        raise MovimentacaoInvalida(f"O saldo de {item} já é {contado}: nada a ajustar.")
    doc = _documento(Tipo.AJUSTE, usuario, data, motivo=justificativa.strip())
    linha = Linha(item=item, quantidade=abs(diferenca))
    if diferenca > 0:
        _mover(doc, item, linha, externo, estoque)
    else:
        _mover(doc, item, linha, estoque, externo)
    return doc


@transaction.atomic
def estornar(usuario, movimentacoes, *, justificativa, data=None):
    """Desfaz movimentações com o movimento inverso. O original continua no histórico."""
    _exigir(usuario, "estornar")
    if not justificativa.strip():
        raise MovimentacaoInvalida("Informe a justificativa do estorno.")
    movimentacoes = list(movimentacoes)
    _sem_linhas(movimentacoes)
    travados = _travar(m.item for m in movimentacoes)
    doc = _documento(Tipo.ESTORNO, usuario, data, motivo=justificativa.strip())
    for original in sorted(movimentacoes, key=lambda m: -m.pk):  # do mais recente ao mais antigo
        original = Movimentacao.objects.select_related("documento", "unidade").get(pk=original.pk)
        if original.documento.tipo == Tipo.ESTORNO:
            raise MovimentacaoInvalida("Um estorno não pode ser estornado: registre o lançamento de novo.")
        if Movimentacao.objects.filter(estorno_de=original).exists():
            raise MovimentacaoInvalida(f"A movimentação #{original.pk} já foi estornada.")
        linha = Linha(item=original.item, quantidade=original.quantidade, unidade=original.unidade,
                      custo_unitario=original.custo_unitario)
        _mover(doc, travados[original.item_id], linha, original.destino, original.origem, estorno_de=original)
    return doc
