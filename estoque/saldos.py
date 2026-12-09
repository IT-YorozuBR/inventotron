"""Saldos calculados a partir das movimentações, sempre com agregação no banco."""
from collections import defaultdict

from django.db.models import Case, F, IntegerField, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce

from .models import Local, Movimentacao

Tipo = Local.Tipo


class Status:
    OK = "ok"
    BAIXO = "baixo"
    ZERADO = "zerado"
    ROTULOS = {OK: "OK", BAIXO: "Abaixo do mínimo", ZERADO: "Zerado"}


def _soma(lado, tipo):
    """Quantidade total que entrou (lado="destino") ou saiu (lado="origem") de locais do tipo."""
    consulta = (Movimentacao.objects.filter(item=OuterRef("pk"), **{f"{lado}__tipo": tipo})
                .order_by().values("item").annotate(total=Sum("quantidade")).values("total"))
    return Coalesce(Subquery(consulta, output_field=IntegerField()), 0)


def _liquido(tipo):
    return _soma("destino", tipo) - _soma("origem", tipo)


def com_saldos(itens):
    """Anota disponivel, com_defeito, em_uso e status em uma consulta de Item."""
    return itens.annotate(
        disponivel=_liquido(Tipo.ESTOQUE),
        com_defeito=_liquido(Tipo.DEFEITO),
        em_uso=_liquido(Tipo.POSSE),
    ).annotate(status=Case(
        When(disponivel__lte=0, then=Value(Status.ZERADO)),
        When(disponivel__lt=F("estoque_minimo"), then=Value(Status.BAIXO)),
        default=Value(Status.OK),
    ))


def saldo(item, local):
    """Quantidade do item em um local."""
    r = Movimentacao.objects.filter(item=item).aggregate(
        entrou=Coalesce(Sum("quantidade", filter=Q(destino=local)), 0),
        saiu=Coalesce(Sum("quantidade", filter=Q(origem=local)), 0))
    return r["entrou"] - r["saiu"]


def conteudo(filtro=Q(), itens=None):
    """{(item_id, local_id): quantidade > 0} nos locais que atendem ao filtro (sobre Local)."""
    base = Movimentacao.objects.order_by()
    if itens is not None:
        base = base.filter(item__in=itens)
    locais = Local.objects.filter(filtro).values("pk")
    total = defaultdict(int)
    for linha in (base.filter(destino__in=locais).values("item", "destino")
                  .annotate(q=Sum("quantidade"))):
        total[(linha["item"], linha["destino"])] += linha["q"]
    for linha in (base.filter(origem__in=locais).values("item", "origem")
                  .annotate(q=Sum("quantidade"))):
        total[(linha["item"], linha["origem"])] -= linha["q"]
    return {chave: q for chave, q in total.items() if q > 0}


def posses(filtro=Q(), itens=None):
    """Como conteudo(), só nos locais de posse (pessoas, setores, máquinas)."""
    return conteudo(filtro & Q(tipo=Tipo.POSSE), itens)
