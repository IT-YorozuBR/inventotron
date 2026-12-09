from datetime import date
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from inventario.listas import ATIVOS, listar, por_texto
from inventario.models import Equipamento, Pessoa, Setor

from . import formularios as f, linhas, saldos, servicos
from .models import Categoria, Documento, Item, Local, Movimentacao, Unidade
from .servicos import MovimentacaoInvalida

ver = permission_required("estoque.view_item", raise_exception=True)
registra = permission_required("estoque.registrar", raise_exception=True)
LOCAIS_RELACIONADOS = ["pessoa__setor", "setor", "equipamento"]


def doc_url(doc):
    return reverse("estoque:lancamento", args=[doc.pk])


def _mov_relacionadas(consulta):
    return consulta.select_related(
        "documento__registrado_por", "documento__entregue_por", "item", "unidade", "estorno_de",
        *[f"{lado}__{r}" for lado in ("origem", "destino") for r in ("pessoa", "setor", "equipamento")])


# ----- itens -----

def _filtrar_itens(p):
    consulta = saldos.com_saldos(Item.objects.select_related("categoria"))
    for palavra in p.get("q", "").split()[:6]:
        consulta = consulta.filter(
            Q(nome__unaccent__icontains=palavra) | Q(marca__unaccent__icontains=palavra)
            | Q(modelo__unaccent__icontains=palavra) | Q(categoria__nome__unaccent__icontains=palavra)
            | Q(pk__in=Unidade.objects.filter(Q(numero_serie__icontains=palavra)
                                              | Q(patrimonio__icontains=palavra)).values("item_id")))
    if p.get("categoria", "").isdigit():
        consulta = consulta.filter(categoria_id=p["categoria"])
    if p.get("status") in saldos.Status.ROTULOS:
        consulta = consulta.filter(status=p["status"])
    if p.get("controle") in Item.Controle.values:
        consulta = consulta.filter(controle=p["controle"])
    ativo = p.get("ativo", "sim")
    if ativo in ("sim", "nao"):
        consulta = consulta.filter(ativo=ativo == "sim")
    return consulta


@ver
def itens(request):
    filtros = [("categoria", "Categoria", [(str(c.pk), c.nome) for c in Categoria.objects.all()]),
               ("status", "Situação", list(saldos.Status.ROTULOS.items())),
               ("controle", "Controle", Item.Controle.choices)]
    cabecalho = ["Categoria", "Item", "Marca", "Modelo", "Unidade", "Controle", "Estoque mínimo", "Disponível",
                 "Em uso", "Com defeito", "Situação", "Ativo"]

    def linha(i):
        return [i.categoria.nome, i.nome, i.marca, i.modelo, i.get_unidade_display(), i.get_controle_display(),
                i.estoque_minimo, i.disponivel, i.em_uso, i.com_defeito, saldos.Status.ROTULOS[i.status],
                "sim" if i.ativo else "não"]

    ordens = {"nome": "nome", "categoria": "categoria__nome", "disponivel": "disponivel", "em_uso": "em_uso",
              "minimo": "estoque_minimo", "status": "status"}
    return listar(request, _filtrar_itens(request.GET), "estoque/itens.html", ordens, "nome",
                  ("estoque", cabecalho, linha), {"filtros": filtros, "ativos": ATIVOS})


def _ultimo_custo(item):
    return (Movimentacao.objects.filter(item=item, custo_unitario__isnull=False,
                                        documento__tipo__in=[Documento.Tipo.ENTRADA, Documento.Tipo.SALDO_INICIAL])
            .select_related("documento").order_by("-documento__data", "-pk").first())


@ver
def item(request, pk):
    obj = get_object_or_404(saldos.com_saldos(Item.objects.select_related("categoria")), pk=pk)
    em_posse = saldos.posses(itens=[obj])
    locais = Local.objects.select_related(*LOCAIS_RELACIONADOS).in_bulk({l for _, l in em_posse})
    onde = sorted(({"local": locais[l], "quantidade": q} for (_, l), q in em_posse.items()),
                  key=lambda x: str(x["local"]).lower())
    unidades = obj.unidades.select_related("local__pessoa", "local__setor", "local__equipamento")
    historico = _mov_relacionadas(obj.movimentacoes.all()).order_by("-documento__data", "-pk")
    return render(request, "estoque/item.html", {
        "item": obj, "onde": onde, "unidades": unidades, "status": saldos.Status.ROTULOS[obj.status],
        "ultimo_custo": _ultimo_custo(obj),
        "historico": Paginator(historico, 50).get_page(request.GET.get("pagina"))})


def cadastro_item(request, pk=None):
    if not request.user.has_perm("estoque.change_item" if pk else "estoque.add_item"):
        raise PermissionDenied
    obj = get_object_or_404(Item, pk=pk) if pk else None
    form = f.ItemForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        salvo = form.save()
        messages.success(request, f"Item {salvo} salvo.")
        if request.POST.get("outro"):
            return redirect("estoque:novo_item")
        return redirect(salvo)
    return render(request, "estoque/item_form.html", {"form": form, "obj": obj})


@permission_required("estoque.ajustar", raise_exception=True)
def ajuste(request, pk):
    obj = get_object_or_404(saldos.com_saldos(Item.objects.all()), pk=pk)
    if obj.serializado:
        messages.error(request, "Itens individuais não têm ajuste: registre uma entrada (unidade encontrada) "
                                "ou uma baixa (unidade perdida).")
        return redirect(obj)
    form = f.AjusteForm(request.POST or None, initial={"contado": obj.disponivel})
    if request.method == "POST" and form.is_valid():
        try:
            servicos.ajuste(request.user, obj, form.cleaned_data["contado"],
                            justificativa=form.cleaned_data["justificativa"], data=form.cleaned_data["data"])
            messages.success(request, f"Saldo de {obj} ajustado para {form.cleaned_data['contado']}.")
            return redirect(obj)
        except MovimentacaoInvalida as e:
            form.add_error(None, e.messages)
    return render(request, "estoque/ajuste.html", {"form": form, "item": obj})


# ----- lançamentos -----

def _concluir(request, funcao, *args, sucesso, **kwargs):
    """Chama o serviço; em caso de regra violada devolve a lista de mensagens."""
    try:
        doc = funcao(request.user, *args, **kwargs)
    except MovimentacaoInvalida as e:
        return None, e.messages
    messages.success(request, sucesso(doc))
    return doc, []


@registra
def entrada(request):
    cabecalho = f.CabecalhoEntrada(request.POST or None, request.FILES or None)
    redesenho, erros = [{"item": request.GET.get("item", "")}], []
    if request.method == "POST":
        lidas, redesenho, erros = linhas.entrada(request.POST)
        if cabecalho.is_valid() and not erros:
            doc, erros = _concluir(
                request, servicos.entrada, lidas, **cabecalho.cleaned_data,
                sucesso=lambda d: f"Entrada registrada: {sum(m.quantidade for m in d.movimentacoes.all())} item(ns).")
            if doc:
                return redirect("estoque:entrada" if request.POST.get("outro") else doc_url(doc))
    itens_ativos = Item.objects.filter(ativo=True).select_related("categoria").order_by("categoria__nome", "nome")
    return render(request, "estoque/entrada.html", {
        "cabecalho": cabecalho, "linhas": redesenho, "erros": erros, "itens": itens_ativos})


def _destino_inicial(request):
    inicial = {"entregue_por": request.user.pk}
    if request.GET.get("pessoa", "").isdigit():
        pessoa = Pessoa.objects.filter(pk=request.GET["pessoa"]).first()
        if pessoa:
            inicial.update(pessoa=pessoa.pk, setor=pessoa.setor_id)
    if request.GET.get("maquina", "").isdigit():
        inicial["equipamento"] = request.GET["maquina"]
    if request.GET.get("setor", "").isdigit():
        inicial["setor"] = request.GET["setor"]
    return inicial


def _textos_destino(form):
    """Texto exibido nos campos de busca de pessoa e máquina já escolhidas."""
    valor = form["pessoa"].value()
    pessoa = Pessoa.objects.filter(pk=valor).first() if str(valor or "").isdigit() else None
    valor = form["equipamento"].value()
    maquina = Equipamento.objects.filter(pk=valor).first() if str(valor or "").isdigit() else None
    return {"pessoa_texto": str(pessoa) if pessoa else "", "maquina_texto": maquina.hostname if maquina else "",
            "setores": Setor.objects.all()}


def _local_destino(dados):
    return Local.posse(pessoa=dados.get("pessoa"), setor=dados.get("setor"), equipamento=dados.get("equipamento"))


@registra
def entrega(request):
    cabecalho = f.CabecalhoEntrega(request.POST or None, initial=_destino_inicial(request))
    item_inicial = request.GET.get("item", "")
    redesenho = [{"escolha": f"i:{item_inicial}" if item_inicial.isdigit() else "", "quantidade": "1"}]
    erros = []
    if request.method == "POST":
        lidas, redesenho, erros = linhas.entrega(request.POST)
        if cabecalho.is_valid() and not erros:
            d = cabecalho.cleaned_data
            doc, erros = _concluir(
                request, servicos.entrega, _local_destino(d), lidas, data=d["data"], motivo=d["motivo"],
                observacao=d["observacao"], entregue_por=d["entregue_por"],
                sucesso=lambda doc: f"Entrega registrada para {doc.movimentacoes.first().destino}.")
            if doc:
                return redirect("estoque:entrega" if request.POST.get("outro") else doc_url(doc))
    return render(request, "estoque/entrega.html", {
        "cabecalho": cabecalho, "linhas": redesenho, "erros": erros, "opcoes": linhas.opcoes_do_estoque(),
        **_textos_destino(cabecalho)})


# devolução, transferência e baixa partem do que está num local

def _origem(request, permite_estoque=False):
    """Locais de origem a partir de ?pessoa=, ?setor=, ?maquina= ou ?local=estoque|defeito."""
    g = request.GET
    if g.get("pessoa", "").isdigit():
        pessoa = get_object_or_404(Pessoa, pk=g["pessoa"])
        return {"tipo": "pessoa", "obj": pessoa, "texto": str(pessoa),
                "locais": Local.objects.filter(tipo=Local.Tipo.POSSE, pessoa=pessoa)}
    if g.get("setor", "").isdigit():
        setor = get_object_or_404(Setor, pk=g["setor"])
        return {"tipo": "setor", "obj": setor, "texto": str(setor),
                "locais": Local.objects.filter(tipo=Local.Tipo.POSSE, setor=setor)}
    if g.get("maquina", "").isdigit():
        maquina = get_object_or_404(Equipamento, pk=g["maquina"])
        return {"tipo": "maquina", "obj": maquina, "texto": maquina.hostname,
                "locais": Local.objects.filter(tipo=Local.Tipo.POSSE, equipamento=maquina)}
    if permite_estoque and g.get("local") in (Local.Tipo.ESTOQUE, Local.Tipo.DEFEITO):
        local = Local.fixo(g["local"])
        return {"tipo": "local", "obj": local, "texto": str(local), "locais": Local.objects.filter(pk=local.pk)}
    return None


def _mover(request, modo):
    """Tela comum de devolução, transferência e baixa."""
    config = {
        "devolucao": ("Registrar devolução", f.CabecalhoDevolucao, servicos.devolucao, False),
        "transferencia": ("Registrar transferência", f.CabecalhoTransferencia, servicos.transferencia, False),
        "baixa": ("Registrar baixa / descarte", f.CabecalhoBaixa, servicos.baixa, True),
    }
    titulo, classe, funcao, permite_estoque = config[modo]
    origem = _origem(request, permite_estoque)
    conteudo = []
    if origem:
        conteudo = linhas.conteudo_dos_locais(origem["locais"].select_related(*LOCAIS_RELACIONADOS))
        item_inicial = request.GET.get("item", "")
        for c in conteudo:
            c["destaque"] = str(c["item"].pk) == item_inicial
    cabecalho = classe(request.POST or None, initial=_destino_inicial(request) if modo == "transferencia" else None)
    erros = []
    if request.method == "POST" and origem:
        lidas, erros = linhas.marcadas(request.POST, conteudo, com_estado=modo == "devolucao")
        if cabecalho.is_valid() and not erros:
            d = dict(cabecalho.cleaned_data)
            argumentos = []
            if modo == "transferencia":
                argumentos = [None, _local_destino(d)]
                for campo in ("pessoa", "setor", "equipamento"):
                    d.pop(campo)
            else:
                argumentos = [None]
            doc, erros = _concluir(request, funcao, *argumentos, lidas, **d,
                                   sucesso=lambda doc: f"{doc.get_tipo_display()} registrada.")
            if doc:
                return redirect(doc_url(doc))
    contexto = {"modo": modo, "titulo": titulo, "origem": origem, "conteudo": conteudo, "cabecalho": cabecalho,
                "erros": erros, "estados": f.ESTADOS, "permite_estoque": permite_estoque,
                "setores_todos": Setor.objects.all()}
    if modo == "transferencia":
        contexto.update(_textos_destino(cabecalho))
    return render(request, "estoque/mover.html", contexto)


@registra
def devolucao(request):
    return _mover(request, "devolucao")


@registra
def transferencia(request):
    return _mover(request, "transferencia")


@permission_required("estoque.baixar", raise_exception=True)
def baixa(request):
    return _mover(request, "baixa")


@ver
def lancamentos(request):
    p = request.GET
    consulta = Documento.objects.select_related("registrado_por").prefetch_related(
        Prefetch("movimentacoes", queryset=_mov_relacionadas(Movimentacao.objects.order_by("pk"))))
    if p.get("tipo") in Documento.Tipo.values:
        consulta = consulta.filter(tipo=p["tipo"])
    for chave, filtro in (("de", "data__gte"), ("ate", "data__lte")):
        try:
            consulta = consulta.filter(**{filtro: date.fromisoformat(p.get(chave, ""))})
        except ValueError:
            pass
    for palavra in p.get("q", "").split()[:6]:
        consulta = consulta.filter(
            Q(nota_fiscal__icontains=palavra) | Q(fornecedor__unaccent__icontains=palavra)
            | Q(motivo__unaccent__icontains=palavra)
            | Q(movimentacoes__item__nome__unaccent__icontains=palavra)
            | Q(movimentacoes__destino__pessoa__nome__unaccent__icontains=palavra)
            | Q(movimentacoes__origem__pessoa__nome__unaccent__icontains=palavra)
            | Q(movimentacoes__unidade__numero_serie__icontains=palavra)).distinct()
    pagina = Paginator(consulta.order_by("-data", "-pk"), 50).get_page(p.get("pagina"))
    return render(request, "estoque/lancamentos.html", {"pagina": pagina, "f": p, "tipos": Documento.Tipo.choices})


@ver
def lancamento(request, pk):
    doc = get_object_or_404(Documento.objects.select_related("registrado_por", "entregue_por"), pk=pk)
    movs = list(_mov_relacionadas(doc.movimentacoes.all()).order_by("pk"))
    estornadas = set(Movimentacao.objects.filter(estorno_de__in=movs).values_list("estorno_de_id", flat=True))
    for m in movs:
        m.estornada = m.pk in estornadas
    estornavel = doc.tipo != Documento.Tipo.ESTORNO and any(not m.estornada for m in movs)
    return render(request, "estoque/lancamento.html", {
        "doc": doc, "movs": movs, "estornavel": estornavel, "form": f.EstornoForm(),
        "total": sum((m.custo_unitario or 0) * m.quantidade for m in movs)})


@require_POST
@permission_required("estoque.estornar", raise_exception=True)
def estornar(request, pk):
    doc = get_object_or_404(Documento, pk=pk)
    form = f.EstornoForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Informe a justificativa do estorno.")
        return redirect(doc_url(doc))
    pendentes = doc.movimentacoes.filter(estorno__isnull=True)
    try:
        estorno = servicos.estornar(request.user, pendentes, justificativa=form.cleaned_data["justificativa"])
    except MovimentacaoInvalida as e:
        messages.error(request, " ".join(e.messages))
        return redirect(doc_url(doc))
    messages.success(request, f"Lançamento #{doc.pk} estornado.")
    return redirect(doc_url(estorno))


# ----- buscas para os formulários (HTMX) -----

@ver
def buscar_pessoas(request):
    termo = request.GET.get("q", "").strip()
    pessoas = []
    if len(termo) >= 2:
        pessoas = (por_texto(Pessoa.objects.select_related("setor"), "pessoa", termo)
                   .order_by("-ativo", "nome")[:12])
    return render(request, "estoque/_opcoes_pessoas.html", {"pessoas": pessoas, "termo": termo})


@ver
def buscar_maquinas(request):
    termo = request.GET.get("q", "").strip()
    maquinas = []
    if len(termo) >= 2:
        maquinas = (por_texto(Equipamento.objects.select_related("setor").prefetch_related("pessoas"),
                              "equipamento", termo).order_by("-ativo", "hostname")[:12])
    return render(request, "estoque/_opcoes_maquinas.html", {"maquinas": maquinas, "termo": termo})


# ----- arquivos (fotos e notas) -----

@ver
def midia(request, caminho):
    raiz = Path(settings.MEDIA_ROOT).resolve()
    arquivo = (raiz / caminho).resolve()
    if not arquivo.is_relative_to(raiz) or not arquivo.is_file():
        raise Http404
    return FileResponse(open(arquivo, "rb"), filename=arquivo.name)
