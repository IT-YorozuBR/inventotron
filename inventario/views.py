import logging
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, permission_required
from django.db import connection, transaction
from django.db.models import ProtectedError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import busca, importador, leitura, monitoramento, pessoas
from .models import ApelidoPessoa, Equipamento, Importacao, Origem, Pessoa, Setor

log = logging.getLogger(__name__)


def pode_importar(view):
    return permission_required("inventario.importar", raise_exception=True)(view)


@login_not_required
def saude(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok")


def inicio(request):
    consulta = request.GET.get("q", "").strip()
    grupos = busca.buscar(consulta)
    if request.GET.get("ir") and (destino := busca.destino_direto(grupos)):
        return redirect(destino)
    contexto = {"consulta": consulta, "grupos": grupos, "pagina_inicial": True,
                "totais": {"maquinas": Equipamento.objects.filter(ativo=True).count(),
                           "pessoas": Pessoa.objects.filter(ativo=True).count(),
                           "setores": Setor.objects.count()}}
    if request.user.has_perm("inventario.importar"):
        contexto["pendentes"] = ApelidoPessoa.objects.filter(status=ApelidoPessoa.Status.PENDENTE).count()
    return render(request, "inventario/inicio.html", contexto)


def resultados(request):
    consulta = request.GET.get("q", "").strip()
    resposta = render(request, "inventario/_resultados.html",
                      {"consulta": consulta, "grupos": busca.buscar(consulta)})
    if request.GET.get("inicial"):
        resposta["HX-Replace-Url"] = "/?" + urlencode({"q": consulta}) if consulta else "/"
    return resposta


def pessoa(request, pk):
    obj = get_object_or_404(Pessoa.objects.select_related("setor"), pk=pk)
    equipamentos = (obj.equipamentos.select_related("setor", "status_rede")
                    .prefetch_related("pessoas", "manutencoes"))
    return render(request, "inventario/pessoa.html", {
        "pessoa": obj, "equipamentos": equipamentos, "apelidos": obj.apelidos.all(),
        "historico_uso": obj.historico_uso.select_related("equipamento", "importacao", "usuario")})


def _contexto_status(equipamento):
    status = getattr(equipamento, "status_rede", None)
    limite = timezone.now() - timedelta(minutes=max(1, settings.MONITOR_INTERVALO_MINUTOS) * 3)
    antigo = bool(status and status.ultima_verificacao and status.ultima_verificacao < limite)
    return {"equipamento": equipamento, "status": status, "desatualizado": antigo}


def equipamento(request, pk):
    obj = get_object_or_404(Equipamento.objects.select_related("setor", "status_rede"), pk=pk)
    usuarios = []
    for p in obj.pessoas.select_related("setor").prefetch_related("equipamentos"):
        usuarios.append({"pessoa": p, "outras": [e for e in p.equipamentos.all() if e.pk != obj.pk]})
    repetidos = Equipamento.objects.none()
    if obj.numero_serie or obj.mac:
        from django.db.models import Q

        filtro = Q()
        if obj.numero_serie:
            filtro |= Q(numero_serie__iexact=obj.numero_serie)
        if obj.mac:
            filtro |= Q(mac__iexact=obj.mac)
        repetidos = Equipamento.objects.filter(filtro).exclude(pk=obj.pk)
    return render(request, "inventario/equipamento.html", {
        **_contexto_status(obj), "usuarios": usuarios, "repetidos": repetidos,
        "homonimos": Equipamento.objects.filter(hostname__iexact=obj.hostname).exclude(pk=obj.pk),
        "manutencoes": obj.manutencoes.all(), "eventos": obj.eventos_status.all()[:20],
        "historico_uso": obj.historico_uso.select_related("pessoa", "importacao", "usuario"),
        "externos": obj.dados_externos.all()})


@require_POST
@permission_required("inventario.change_equipamento", raise_exception=True)
def verificar_agora(request, pk):
    obj = get_object_or_404(Equipamento, pk=pk)
    monitoramento.verificar([obj])
    obj = Equipamento.objects.select_related("status_rede").get(pk=pk)
    if request.htmx:
        return render(request, "inventario/_status.html", _contexto_status(obj))
    return redirect(obj)


def setor(request, pk):
    obj = get_object_or_404(Setor, pk=pk)
    return render(request, "inventario/setor.html", {
        "setor": obj, "pessoas": obj.pessoas.all(),
        "equipamentos": obj.equipamentos.select_related("status_rede").prefetch_related("pessoas")})


# ----- importação -----

@pode_importar
def importar(request):
    if request.method == "POST":
        caminhos, enviados = [], []
        if request.POST.get("fonte") == "pasta":
            caminhos = importador.arquivos_da_pasta()
            if not caminhos:
                messages.error(request, "Não há planilhas .xlsx ou .csv na pasta ./dados.")
                return redirect("importar")
        else:
            enviados = request.FILES.getlist("arquivos")
            if not enviados:
                messages.error(request, "Escolha ao menos um arquivo.")
                return redirect("importar")
            for f in enviados:
                if Path(f.name).suffix.lower() not in leitura.EXTENSOES:
                    messages.error(request, f"{f.name}: envie arquivos .xlsx ou .csv.")
                    return redirect("importar")
                if f.size > settings.TAMANHO_MAXIMO_UPLOAD:
                    messages.error(request, f"{f.name}: arquivo maior que 10 MB.")
                    return redirect("importar")
        importacao = importador.criar_importacao(
            "pasta" if caminhos else "upload", caminhos=caminhos, enviados=enviados, usuario=request.user)
        try:
            importador.simular(importacao)
        except leitura.ErroArquivo as e:
            messages.error(request, str(e))
            return redirect(importacao)
        except Exception as e:
            log.exception("falha na prévia")
            messages.error(request, f"Falha ao analisar os arquivos: {e}")
        return redirect(importacao)
    return render(request, "inventario/importar.html", {
        "arquivos": [p.name for p in importador.arquivos_da_pasta()],
        "historico": Importacao.objects.select_related("usuario")[:50]})


@pode_importar
def importacao(request, pk):
    obj = get_object_or_404(Importacao.objects.select_related("usuario"), pk=pk)
    return render(request, "inventario/importacao.html", {
        "importacao": obj, "r": obj.relatorio,
        "erros": obj.ocorrencias.filter(gravidade="erro"),
        "avisos": obj.ocorrencias.filter(gravidade="aviso")})


@require_POST
@pode_importar
def confirmar_importacao(request, pk):
    obj = get_object_or_404(Importacao, pk=pk, status=Importacao.Status.PREVIA)
    if request.POST.get("acao") == "cancelar":
        Importacao.objects.filter(pk=pk, status=Importacao.Status.PREVIA).update(
            status=Importacao.Status.CANCELADA)
        messages.info(request, "Importação cancelada. Nada foi gravado.")
        return redirect("importar")
    obj.usuario = request.user
    obj.save(update_fields=["usuario"])
    try:
        importador.aplicar(obj)
        messages.success(request, "Importação concluída.")
    except importador.PreviaDesatualizada as e:
        obj.refresh_from_db()
        if obj.status == Importacao.Status.PREVIA:
            importador.simular(obj)
            messages.warning(request, f"{e} Nada foi gravado: revise a nova prévia e confirme novamente.")
        else:
            messages.warning(request, str(e))
    except Exception as e:
        log.exception("falha na importação")
        messages.error(request, f"A importação falhou e nada foi gravado: {e}")
    return redirect(obj)


@pode_importar
def baixar_arquivo(request, pk, indice):
    obj = get_object_or_404(Importacao, pk=pk)
    try:
        info = obj.arquivos[indice]
    except IndexError:
        raise Http404
    caminho = Path(info["caminho"]).resolve()
    if not caminho.is_relative_to(settings.ARQUIVOS_DIR.resolve()) or not caminho.is_file():
        raise Http404
    return FileResponse(open(caminho, "rb"), as_attachment=True, filename=info["nome"])


# ----- revisão -----

@pode_importar
def pendencias(request):
    if request.method == "POST":
        apelido = get_object_or_404(ApelidoPessoa.objects.select_related("pessoa"), pk=request.POST.get("apelido"))
        acao = request.POST.get("acao", "")
        if acao == "confirmar":
            pessoas.reatribuir(apelido, apelido.pessoa)
        elif acao == "sem_lista":
            if apelido.pessoa.matricula:
                pessoas.desvincular(apelido)
            else:
                pessoas.reatribuir(apelido, apelido.pessoa)
        elif acao == "escolher":
            from .normalizar import matricula

            valor = (request.POST.get("matricula") or request.POST.get("outra") or "").strip()
            destino = Pessoa.objects.filter(matricula=matricula(valor)).first() if valor else None
            if not destino:
                messages.error(request, "Matrícula não encontrada.")
                return redirect("pendencias")
            pessoas.reatribuir(apelido, destino)
        messages.success(request, f"{apelido.nome_planilha}: decisão gravada.")
        return redirect("pendencias")
    lista = list(ApelidoPessoa.objects.filter(status__in=["pendente", "conferir"])
                 .select_related("pessoa__setor").prefetch_related("pessoa__equipamentos")
                 .order_by("-status", "chave"))
    por_matricula = Pessoa.objects.in_bulk({m for a in lista for m in a.candidatos}, field_name="matricula")
    for a in lista:
        a.opcoes = [por_matricula[m] for m in a.candidatos if m in por_matricula]
    return render(request, "inventario/pendencias.html", {
        "lista": lista, "colaboradores": Pessoa.objects.filter(matricula__isnull=False, ativo=True)})


@pode_importar
def ausentes(request):
    if request.method == "POST":
        acao = request.POST.get("acao")
        conjuntos = [(Equipamento, request.POST.getlist("equipamento")), (Pessoa, request.POST.getlist("pessoa"))]
        total, protegidos = 0, []
        if acao == "excluir" and not request.POST.get("confirmo"):
            messages.error(request, "Marque a caixa de confirmação para excluir.")
            return redirect("ausentes")
        with transaction.atomic():
            for modelo, ids in conjuntos:
                nome = modelo._meta.model_name
                for obj in modelo.objects.filter(pk__in=[i for i in ids if i.isdigit()], ativo=False):
                    if acao == "excluir" and request.user.has_perm(f"inventario.delete_{nome}"):
                        try:
                            with transaction.atomic():
                                obj.delete()
                            total += 1
                        except ProtectedError:  # tem histórico no estoque
                            protegidos.append(str(obj))
                    elif acao == "manter" and request.user.has_perm(f"inventario.change_{nome}"):
                        # Vira cadastro manual: a próxima importação não o marca de novo.
                        obj.ativo, obj.ausente_desde, obj.origem = True, None, Origem.MANUAL
                        obj.save()
                        total += 1
        messages.success(request, f"{total} registro(s) {'excluído(s)' if acao == 'excluir' else 'reativado(s)'}.")
        if protegidos:
            messages.warning(request, "Não excluídos porque têm histórico no estoque (o histórico não pode ser "
                                      f"apagado): {', '.join(protegidos)}.")
        return redirect("ausentes")
    return render(request, "inventario/ausentes.html", {
        "equipamentos": Equipamento.objects.filter(ativo=False),
        "pessoas": Pessoa.objects.filter(ativo=False)})
