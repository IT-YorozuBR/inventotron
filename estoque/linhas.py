"""Leitura das linhas de itens enviadas pelos formulários de lançamento.

Cada função devolve (linhas para os serviços, linhas para redesenhar o formulário, erros).
"""
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import Q

from . import saldos
from .models import Item, Local, Movimentacao, Unidade
from .servicos import Linha


def _inteiro(texto):
    texto = (texto or "").strip()
    return int(texto) if texto.isdigit() else None


def decimal_br(texto):
    """'1.234,56', '1234,56' ou '1234.56' → Decimal. Vazio → None. Inválido → ValueError."""
    texto = (texto or "").strip().replace("R$", "").replace(" ", "")
    if not texto:
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        valor = Decimal(texto)
    except InvalidOperation:
        raise ValueError
    if valor < 0 or valor.as_tuple().exponent < -2:
        raise ValueError
    return valor


def identificacoes(texto):
    """Uma unidade por linha: 'série', 'série; patrimônio' ou colado do Excel (tab)."""
    for linha in (texto or "").splitlines():
        if not linha.strip():
            continue
        partes = re.split(r"[;\t]", linha, maxsplit=1)
        serie = partes[0].strip()
        patrimonio = partes[1].strip() if len(partes) > 1 else ""
        yield serie, patrimonio


# ----- entrada -----

def entrada(post):
    itens = Item.objects.in_bulk([int(i) for i in post.getlist("item") if i.isdigit()])
    linhas, redesenho, erros = [], [], []
    campos = zip(post.getlist("item"), post.getlist("quantidade"), post.getlist("custo"), post.getlist("series"))
    for numero, (item_id, quantidade, custo, series) in enumerate(campos, start=1):
        redesenho.append({"item": item_id, "quantidade": quantidade, "custo": custo, "series": series})
        if not item_id and not quantidade.strip() and not series.strip() and not custo.strip():
            continue  # linha em branco
        item = itens.get(int(item_id)) if item_id.isdigit() else None
        if item is None:
            erros.append(f"Linha {numero}: escolha o item.")
            continue
        try:
            valor = decimal_br(custo)
        except ValueError:
            erros.append(f"Linha {numero} ({item}): custo inválido. Use, por exemplo, 39,90.")
            continue
        if item.serializado:
            unidades = list(identificacoes(series))
            if not unidades:
                erros.append(f"Linha {numero} ({item}): informe os números de série ou patrimônios, um por linha.")
                continue
            if quantidade.strip() and _inteiro(quantidade) != len(unidades):
                erros.append(f"Linha {numero} ({item}): quantidade {quantidade} mas {len(unidades)} "
                             "número(s) de série informados.")
                continue
            linhas += [Linha(item, numero_serie=s, patrimonio=p, custo_unitario=valor) for s, p in unidades]
        else:
            q = _inteiro(quantidade)
            if not q:
                erros.append(f"Linha {numero} ({item}): informe a quantidade (número inteiro maior que zero).")
                continue
            linhas.append(Linha(item, q, custo_unitario=valor))
    if not linhas and not erros:
        erros.append("Informe ao menos um item.")
    return linhas, redesenho, erros


# ----- entrega (do estoque) -----

def opcoes_do_estoque():
    """Itens por quantidade com saldo e unidades individuais em estoque, para o campo "item"."""
    quantidade = [i for i in saldos.com_saldos(Item.objects.filter(ativo=True, controle=Item.Controle.QUANTIDADE)
                                               .select_related("categoria")) if i.disponivel > 0]
    unidades = (Unidade.objects.filter(local__tipo=Local.Tipo.ESTOQUE, item__ativo=True)
                .select_related("item__categoria").order_by("item__nome", "numero_serie", "patrimonio"))
    grupos = defaultdict(list)
    for i in quantidade:
        grupos[i.categoria.nome].append((f"i:{i.pk}", f"{i} — {i.disponivel} disponível(is)"))
    for u in unidades:
        grupos[u.item.categoria.nome].append((f"u:{u.pk}", f"{u.item} — {u.identificacao()}"))
    return [(categoria, sorted(opcoes, key=lambda o: o[1].lower())) for categoria, opcoes in sorted(grupos.items())]


def entrega(post):
    escolhas, quantidades = post.getlist("escolha"), post.getlist("quantidade")
    itens = Item.objects.in_bulk([int(e[2:]) for e in escolhas if e.startswith("i:") and e[2:].isdigit()])
    unidades = Unidade.objects.select_related("item").in_bulk(
        [int(e[2:]) for e in escolhas if e.startswith("u:") and e[2:].isdigit()])
    linhas, redesenho, erros, vistas = [], [], [], set()
    for numero, (escolha, quantidade) in enumerate(zip(escolhas, quantidades), start=1):
        redesenho.append({"escolha": escolha, "quantidade": quantidade})
        if not escolha:
            continue
        tipo, _, pk = escolha.partition(":")
        pk = int(pk) if pk.isdigit() else None
        if tipo == "u" and pk in unidades:
            if pk in vistas:
                erros.append(f"Linha {numero}: a unidade {unidades[pk].identificacao()} está repetida.")
                continue
            vistas.add(pk)
            linhas.append(Linha(unidades[pk].item, unidade=unidades[pk]))
        elif tipo == "i" and pk in itens:
            q = _inteiro(quantidade)
            if not q:
                erros.append(f"Linha {numero} ({itens[pk]}): informe a quantidade.")
                continue
            linhas.append(Linha(itens[pk], q))
        else:
            erros.append(f"Linha {numero}: item não encontrado.")
    if not linhas and not erros:
        erros.append("Informe ao menos um item.")
    return linhas, redesenho, erros


# ----- devolução, transferência e baixa (a partir do que está num local) -----

def conteudo_dos_locais(locais):
    """Linhas do que está nos locais: [{chave, local, item, unidade, quantidade}]."""
    locais = {l.pk: l for l in locais}
    if not locais:
        return []
    por_item = saldos.conteudo(Q(pk__in=locais))
    itens = Item.objects.select_related("categoria").in_bulk({i for i, _ in por_item})
    linhas = []
    for (item_id, local_id), quantidade in por_item.items():
        item = itens[item_id]
        if not item.serializado:
            linhas.append({"chave": f"q-{local_id}-{item_id}", "local": locais[local_id], "item": item,
                           "unidade": None, "quantidade": quantidade})
    for u in Unidade.objects.filter(local_id__in=locais).select_related("item__categoria"):
        linhas.append({"chave": f"u-{u.pk}", "local": locais[u.local_id], "item": u.item, "unidade": u,
                       "quantidade": 1})
    return sorted(linhas, key=lambda l: (str(l["local"]), l["item"].nome.lower(),
                                         l["unidade"].identificacao() if l["unidade"] else ""))


def marcadas(post, conteudo, com_estado=False):
    """Lê as quantidades digitadas (q-…) e unidades marcadas (u-…) sobre o conteúdo exibido."""
    linhas, erros = [], []
    for c in conteudo:
        valor = post.get(c["chave"], "").strip()
        if c["unidade"] is not None:
            quantidade = 1 if valor else 0
        elif not valor or valor == "0":
            quantidade = 0
        elif valor.isdigit():
            quantidade = int(valor)
        else:
            erros.append(f"{c['item']}: quantidade inválida.")
            continue
        c["marcado"] = valor
        c["estado"] = post.get(f"e-{c['chave']}", Movimentacao.Estado.BOM)
        if quantidade == 0:
            continue
        if quantidade > c["quantidade"]:
            erros.append(f"{c['item']}: há {c['quantidade']} com “{c['local']}” e foram informados {quantidade}.")
            continue
        estado = c["estado"] if com_estado else ""
        if com_estado and estado not in Movimentacao.Estado.values:
            estado = Movimentacao.Estado.BOM
        linhas.append(Linha(c["item"], quantidade, unidade=c["unidade"], origem=c["local"], estado=estado))
    if not linhas and not erros:
        erros.append("Informe a quantidade ou marque ao menos um item.")
    return linhas, erros
