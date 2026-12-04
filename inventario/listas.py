"""Listagens com filtros, relatórios, exportação para Excel e telas de cadastro."""
from io import BytesIO

import openpyxl
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from openpyxl.styles import Font

from . import formularios
from .models import Equipamento, IndiceBusca, Manutencao, Pessoa, Setor, Vinculo
from .normalizar import sem_acento

VAZIO = "-"  # valor de filtro para "não informado"
POR_PAGINA = 50


# ----- utilitários -----

def por_texto(consulta, tipo, texto):
    """Filtro de texto sem diferenciar acentos, usando o índice da busca."""
    for palavra in sem_acento(texto).split()[:6]:
        ids = IndiceBusca.objects.filter(tipo=tipo, valor_norm__contains=palavra).values("objeto_id")
        consulta = consulta.filter(pk__in=ids)
    return consulta


def planilha_excel(nome, abas):
    """abas: [(título, cabeçalho, linhas)]"""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for titulo, cabecalho, linhas in abas:
        ws = wb.create_sheet(titulo[:31])
        ws.append(cabecalho)
        for celula in ws[1]:
            celula.font = Font(bold=True)
        larguras = [len(c) for c in cabecalho]
        for linha in linhas:
            ws.append(["" if v is None else v for v in linha])
            for i, celula in enumerate(ws[ws.max_row]):
                if isinstance(celula.value, str):
                    celula.data_type = "s"  # texto nunca vira fórmula
                larguras[i] = max(larguras[i], len(str(celula.value or "")))
        for i, largura in enumerate(larguras, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = min(largura + 2, 60)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    saida = BytesIO()
    wb.save(saida)
    resposta = HttpResponse(
        saida.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resposta["Content-Disposition"] = f'attachment; filename="{nome}-{timezone.localdate():%Y%m%d}.xlsx"'
    return resposta


def listar(request, consulta, template, ordens, padrao, exportar, contexto):
    ordem = request.GET.get("ordem", padrao)
    if ordem.lstrip("-") not in ordens:
        ordem = padrao
    campo = ordens[ordem.lstrip("-")]
    consulta = consulta.order_by(("-" if ordem.startswith("-") else "") + campo, "pk")
    if request.GET.get("exportar"):
        nome, cabecalho, linha = exportar
        return planilha_excel(nome, [(nome.capitalize(), cabecalho, (linha(o) for o in consulta))])
    pagina = Paginator(consulta, POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, template, {**contexto, "pagina": pagina, "ordem": ordem, "f": request.GET})


def _opcoes(modelo, campo):
    valores = [(v, v) for v in formularios.valores_de(modelo, campo)]
    if modelo.objects.filter(**{campo: ""}).exists():
        valores.append((VAZIO, "(não informado)"))
    return valores


def _setores():
    return [(str(s.pk), s.nome) for s in Setor.objects.all()] + [("0", "(sem setor)")]


def _igual(consulta, parametros, campos):
    for campo in campos:
        valor = parametros.get(campo)
        if valor:
            consulta = consulta.filter(**{campo: "" if valor == VAZIO else valor})
    return consulta


def _setor_e_ativo(consulta, parametros):
    setor = parametros.get("setor", "")
    if setor == "0":
        consulta = consulta.filter(setor__isnull=True)
    elif setor.isdigit():
        consulta = consulta.filter(setor_id=setor)
    ativo = parametros.get("ativo", "sim")
    if ativo in ("sim", "nao"):
        consulta = consulta.filter(ativo=ativo == "sim")
    return consulta


ATIVOS = [("sim", "Ativos"), ("nao", "Inativos"), ("todos", "Todos")]
REDE = [("online", "Online"), ("offline", "Offline"), ("sem", "Sem verificação")]


# ----- máquinas -----

def _repetidos(campo):
    return (Equipamento.objects.filter(ativo=True).exclude(**{campo: ""}).values(campo)
            .annotate(n=Count("pk")).filter(n__gt=1).values_list(campo, flat=True))


PROBLEMAS = {
    "em_uso_sem_usuario": ("Em uso sem usuário", lambda: Q(situacao__iexact="Em uso", vinculos__isnull=True)),
    "disponivel_com_usuario": ("Disponível com usuário",
                               lambda: Q(situacao__iexact="Disponível", vinculos__isnull=False)),
    "repetidos": ("Série ou MAC repetido",
                  lambda: Q(numero_serie__in=_repetidos("numero_serie")) | Q(mac__in=_repetidos("mac"))),
    "sem_serie": ("Sem número de série", lambda: Q(numero_serie="")),
    "sem_mac": ("Sem endereço MAC", lambda: Q(mac="")),
    "sem_setor": ("Sem setor", lambda: Q(setor__isnull=True)),
    "sem_ip": ("Sem IP cadastrado", lambda: Q(ip__isnull=True)),
    "ip_divergente": ("IP cadastrado desatualizado", lambda: Q(status_rede__ip_divergente=True)),
}


def filtrar_maquinas(parametros):
    consulta = Equipamento.objects.select_related("setor", "status_rede").prefetch_related("pessoas")
    consulta = por_texto(consulta, "equipamento", parametros.get("q", ""))
    consulta = _igual(consulta, parametros, ["tipo", "marca", "modelo", "situacao", "propriedade"])
    consulta = _setor_e_ativo(consulta, parametros)
    memoria = parametros.get("memoria", "")
    if memoria == "0":
        consulta = consulta.filter(memoria_gb__isnull=True)
    elif memoria.isdigit():
        consulta = consulta.filter(memoria_gb=memoria)
    rede = parametros.get("rede")
    if rede in ("online", "offline"):
        consulta = consulta.filter(status_rede__online=rede == "online")
    elif rede == "sem":
        consulta = consulta.filter(Q(status_rede__isnull=True) | Q(status_rede__online__isnull=True))
    problema = PROBLEMAS.get(parametros.get("problema", ""))
    if problema:
        consulta = consulta.filter(pk__in=Equipamento.objects.filter(problema[1]()).values("pk"))
    return consulta


def _rede_texto(e):
    status = getattr(e, "status_rede", None)
    if not status or status.online is None:
        return "sem verificação"
    return "online" if status.online else "offline"


def _ultima_online(e):
    status = getattr(e, "status_rede", None)
    if status and status.ultima_online:
        return timezone.localtime(status.ultima_online).strftime("%d/%m/%Y %H:%M")
    return ""


def maquinas(request):
    cabecalho = ["Nome da máquina", "Tipo", "Marca", "Modelo", "Número de série", "Patrimônio", "MAC",
                 "IP cadastrado", "IP no DNS", "Memória (GB)", "Propriedade", "Situação", "Setor", "Usuários",
                 "Matrículas", "Rede", "Última vez online", "Observações", "Ativo"]

    def linha(e):
        usuarios = e.pessoas.all()
        status = getattr(e, "status_rede", None)
        return [e.hostname, e.tipo, e.marca, e.modelo, e.numero_serie, e.patrimonio, e.mac, e.ip,
                status.ip_resolvido if status else "", e.memoria_gb, e.propriedade, e.situacao,
                e.setor.nome if e.setor else "", ", ".join(p.nome for p in usuarios),
                ", ".join(p.matricula for p in usuarios if p.matricula), _rede_texto(e), _ultima_online(e),
                e.observacoes, "sim" if e.ativo else "não"]

    memorias = (Equipamento.objects.exclude(memoria_gb=None).order_by("memoria_gb")
                .values_list("memoria_gb", flat=True).distinct())
    filtros = [
        ("tipo", "Tipo", _opcoes(Equipamento, "tipo")),
        ("situacao", "Situação", _opcoes(Equipamento, "situacao")),
        ("propriedade", "Propriedade", _opcoes(Equipamento, "propriedade")),
        ("marca", "Marca", _opcoes(Equipamento, "marca")),
        ("modelo", "Modelo", _opcoes(Equipamento, "modelo")),
        ("memoria", "Memória", [(str(m), f"{m} GB") for m in memorias] + [("0", "(não informado)")]),
        ("setor", "Setor", _setores()),
        ("rede", "Rede", REDE),
        ("problema", "Verificar", [(k, v[0]) for k, v in PROBLEMAS.items()]),
    ]
    ordens = {"nome": "hostname", "tipo": "tipo", "modelo": "modelo", "serie": "numero_serie",
              "situacao": "situacao", "setor": "setor__nome", "visto": "status_rede__ultima_online"}
    return listar(request, filtrar_maquinas(request.GET), "inventario/lista_maquinas.html", ordens, "nome",
                  ("maquinas", cabecalho, linha), {"filtros": filtros, "ativos": ATIVOS})


# ----- pessoas -----

def pessoas(request):
    p = request.GET
    consulta = Pessoa.objects.select_related("setor").prefetch_related("equipamentos")
    consulta = _setor_e_ativo(por_texto(consulta, "pessoa", p.get("q", "")), p)
    consulta = _igual(consulta, p, ["tipo"])
    if p.get("maquinas") in ("com", "sem"):
        com = Vinculo.objects.values("pessoa_id")
        consulta = consulta.filter(pk__in=com) if p["maquinas"] == "com" else consulta.exclude(pk__in=com)
    if p.get("matricula") in ("com", "sem"):
        consulta = consulta.filter(matricula__isnull=p["matricula"] == "sem")
    filtros = [
        ("setor", "Setor", _setores()),
        ("maquinas", "Máquinas", [("com", "Com máquina"), ("sem", "Sem máquina")]),
        ("matricula", "Matrícula", [("com", "Com matrícula"), ("sem", "Sem matrícula")]),
        ("tipo", "Tipo", Pessoa.Tipo.choices),
    ]
    cabecalho = ["Matrícula", "Nome", "Setor", "Cargo", "E-mail", "Tipo", "Máquinas", "Ativo"]

    def linha(o):
        return [o.matricula, o.nome, o.setor.nome if o.setor else "", o.cargo, o.email, o.get_tipo_display(),
                ", ".join(e.hostname for e in o.equipamentos.all()), "sim" if o.ativo else "não"]

    ordens = {"nome": "nome", "matricula": "matricula", "setor": "setor__nome", "email": "email"}
    return listar(request, consulta, "inventario/lista_pessoas.html", ordens, "nome",
                  ("pessoas", cabecalho, linha), {"filtros": filtros, "ativos": ATIVOS})


# ----- setores -----

def _setores_com_totais():
    return Setor.objects.annotate(
        n_pessoas=Count("pessoas", filter=Q(pessoas__ativo=True), distinct=True),
        n_maquinas=Count("equipamentos", filter=Q(equipamentos__ativo=True), distinct=True),
        n_online=Count("equipamentos", distinct=True,
                       filter=Q(equipamentos__ativo=True, equipamentos__status_rede__online=True)))


def setores(request):
    consulta = por_texto(_setores_com_totais(), "setor", request.GET.get("q", ""))
    ordens = {"nome": "nome", "pessoas": "n_pessoas", "maquinas": "n_maquinas", "online": "n_online"}
    return listar(request, consulta, "inventario/lista_setores.html", ordens, "nome",
                  ("setores", ["Setor", "Pessoas", "Máquinas", "Online"],
                   lambda s: [s.nome, s.n_pessoas, s.n_maquinas, s.n_online]), {"filtros": []})


# ----- manutenções -----

def manutencoes(request):
    p = request.GET
    consulta = Manutencao.objects.select_related("equipamento", "equipamento__setor")
    consulta = _igual(por_texto(consulta, "manutencao", p.get("q", "")), p, ["tipo", "categoria"])
    datas = {}
    for nome, filtro in (("de", "data__date__gte"), ("ate", "data__date__lte")):
        try:
            datas[filtro] = timezone.datetime.strptime(p.get(nome, ""), "%Y-%m-%d").date()
        except ValueError:
            pass
    consulta = consulta.filter(**datas)
    filtros = [("tipo", "Tipo", _opcoes(Manutencao, "tipo")),
               ("categoria", "Categoria", _opcoes(Manutencao, "categoria"))]

    def linha(m):
        return [timezone.localtime(m.data).strftime("%d/%m/%Y %H:%M") if m.data else "", m.equipamento.hostname,
                m.equipamento.setor.nome if m.equipamento.setor else "", m.categoria, m.tipo, m.descricao]

    ordens = {"data": "data", "maquina": "equipamento__hostname", "tipo": "tipo", "categoria": "categoria"}
    return listar(request, consulta, "inventario/lista_manutencoes.html", ordens, "-data",
                  ("manutencoes", ["Data", "Máquina", "Setor", "Categoria", "Tipo", "Descrição"], linha),
                  {"filtros": filtros, "datas": True})


# ----- relatórios -----

def _distribuicao(titulo, parametro, campo, rotulo=str):
    linhas = []
    for item in (Equipamento.objects.filter(ativo=True).values(campo).annotate(n=Count("pk")).order_by("-n", campo)):
        valor = item[campo]
        vazio = valor in (None, "")
        linhas.append({"rotulo": "(não informado)" if vazio else rotulo(valor), "n": item["n"],
                       "filtro": f"{parametro}={'0' if parametro == 'memoria' else VAZIO}" if vazio else None,
                       "parametro": parametro, "valor": valor})
    return {"titulo": titulo, "linhas": linhas}


def relatorios(request):
    ativos = Equipamento.objects.filter(ativo=True)
    resumo = [
        ("Máquinas ativas", ativos.count(), ""),
        ("Em uso", ativos.filter(situacao__iexact="Em uso").count(), "situacao=Em uso"),
        ("Disponíveis", ativos.filter(situacao__iexact="Disponível").count(), "situacao=Disponível"),
        ("Online", ativos.filter(status_rede__online=True).count(), "rede=online"),
        ("Offline", ativos.filter(status_rede__online=False).count(), "rede=offline"),
        ("Alugadas", ativos.filter(propriedade__iexact="Alugado").count(), "propriedade=Alugado"),
    ]
    distribuicoes = [
        _distribuicao("Por tipo", "tipo", "tipo"),
        _distribuicao("Por situação", "situacao", "situacao"),
        _distribuicao("Por propriedade", "propriedade", "propriedade"),
        _distribuicao("Por marca", "marca", "marca"),
        _distribuicao("Por modelo", "modelo", "modelo"),
        _distribuicao("Por memória", "memoria", "memoria_gb", lambda v: f"{v} GB"),
    ]
    verificar = [(chave, titulo, ativos.filter(pk__in=Equipamento.objects.filter(filtro()).values("pk")).count())
                 for chave, (titulo, filtro) in PROBLEMAS.items()]
    setores_ = list(_setores_com_totais().order_by("-n_maquinas", "nome"))
    if request.GET.get("exportar"):
        abas = [("Resumo", ["Indicador", "Quantidade"], [[r, n] for r, n, _ in resumo]),
                ("Setores", ["Setor", "Pessoas", "Máquinas", "Online"],
                 [[s.nome, s.n_pessoas, s.n_maquinas, s.n_online] for s in setores_])]
        abas += [(d["titulo"], ["Item", "Máquinas"], [[x["rotulo"], x["n"]] for x in d["linhas"]])
                 for d in distribuicoes]
        abas.append(("A verificar", ["Situação", "Máquinas"], [[t, n] for _, t, n in verificar]))
        return planilha_excel("relatorio", abas)
    return render(request, "inventario/relatorios.html", {
        "resumo": resumo, "distribuicoes": distribuicoes, "verificar": verificar, "setores": setores_,
        "sem_matricula": Pessoa.objects.filter(ativo=True, tipo="pessoa", matricula__isnull=True).count()})


# ----- cadastro -----

CADASTROS = {
    "maquinas": (Equipamento, formularios.EquipamentoForm, "máquina", "lista_maquinas"),
    "pessoas": (Pessoa, formularios.PessoaForm, "pessoa", "lista_pessoas"),
    "setores": (Setor, formularios.SetorForm, "setor", "lista_setores"),
    "manutencoes": (Manutencao, formularios.ManutencaoForm, "manutenção", "lista_manutencoes"),
}


def cadastro(request, secao, pk=None):
    modelo, classe, nome, lista = CADASTROS[secao]
    acao = "change" if pk else "add"
    if not request.user.has_perm(f"inventario.{acao}_{modelo._meta.model_name}"):
        raise PermissionDenied
    obj = get_object_or_404(modelo, pk=pk) if pk else None
    inicial = {}
    if modelo is Manutencao and request.GET.get("equipamento", "").isdigit():
        inicial["equipamento"] = request.GET["equipamento"]
    da_planilha = bool(obj and getattr(obj, "origem", "") == "planilha")
    form = classe(request.POST or None, instance=obj, initial=inicial)
    if request.method == "POST" and form.is_valid():
        salvo = form.save()
        messages.success(request, f"Cadastro de {nome} salvo.")
        if request.POST.get("outro"):
            return redirect(request.path if not pk else f"novo_{secao}")
        if modelo is Manutencao:
            return redirect(salvo.equipamento)
        return redirect(salvo)
    return render(request, "inventario/cadastro.html", {
        "form": form, "obj": obj, "nome": nome, "lista": lista, "secao": secao,
        "da_planilha": da_planilha, "manutencao": modelo is Manutencao})
