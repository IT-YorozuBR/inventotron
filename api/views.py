"""API somente leitura para o app desktop (busca rápida). Ver o README do projeto.

Formato enxuto: cada coleção vem como {"campos": [...], "linhas": [[...], ...]}.
O índice e o status levam ETag: com If-None-Match igual, a resposta é 304 sem corpo.
"""
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse, HttpResponseNotModified
from django.utils import timezone

from inventario.models import (ApelidoPessoa, Equipamento, EventoStatus, HistoricoUso, Manutencao, Pessoa,
                               Setor, StatusRede, Vinculo)

from .autenticacao import com_token, erro

VERSAO = 1

CAMPOS_PESSOA = ["id", "nome", "matricula", "login", "email", "cargo", "setor", "generica", "ativo",
                 "matricula_planilha", "observacoes", "apelidos"]
CAMPOS_MAQUINA = ["id", "hostname", "patrimonio", "tipo", "marca", "modelo", "numero_serie", "mac", "memoria_gb",
                  "propriedade", "situacao", "setor", "ip", "observacoes", "data_aquisicao", "usuario_planilha",
                  "ativo"]
_COLUNAS_MAQUINA = ["pk", *CAMPOS_MAQUINA[1:11], "setor_id", *CAMPOS_MAQUINA[12:]]
CAMPOS_STATUS = ["id", "online", "metodo", "ultima_verificacao", "ultima_online", "ip_resolvido", "ip_divergente",
                 "detalhe"]


def _data(valor):
    if isinstance(valor, datetime):
        return timezone.localtime(valor).isoformat(timespec="seconds")
    if isinstance(valor, date):
        return valor.isoformat()
    return valor


def _tabela(campos, linhas):
    return {"campos": campos, "linhas": [[_data(v) for v in linha] for linha in linhas]}


def _json(request, dados, etag=False):
    corpo = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).encode()
    if etag:
        valor = '"' + hashlib.sha1(corpo).hexdigest() + '"'
        # O gzip transforma o ETag em fraco (W/"..."); o cliente o devolve assim.
        pedidos = {v.strip().removeprefix("W/") for v in request.headers.get("If-None-Match", "").split(",")}
        if valor in pedidos:
            resposta = HttpResponseNotModified()
            resposta["ETag"] = valor
            return resposta
    resposta = HttpResponse(corpo, content_type="application/json; charset=utf-8")
    if etag:
        resposta["ETag"] = valor
    return resposta


def _linhas_pessoas(filtro=Q()):
    apelidos = defaultdict(list)
    for pessoa_id, nome in (ApelidoPessoa.objects.filter(pessoa__in=Pessoa.objects.filter(filtro))
                            .exclude(nome_planilha="").order_by("pessoa_id", "nome_planilha")
                            .values_list("pessoa_id", "nome_planilha")):
        if nome not in apelidos[pessoa_id]:
            apelidos[pessoa_id].append(nome)
    for (pk, nome, matricula, login, email, cargo, setor_id, tipo, ativo, original, obs) in (
            Pessoa.objects.filter(filtro).order_by("pk").values_list(
                "pk", "nome", "matricula", "login", "email", "cargo", "setor_id", "tipo", "ativo",
                "matricula_original", "observacoes")):
        yield [pk, nome, matricula, login, email, cargo, setor_id, tipo == Pessoa.Tipo.GENERICA, ativo,
               original if original and original.upper() != (matricula or "") else "", obs, apelidos.get(pk, [])]


def _linhas_maquinas(filtro=Q()):
    return Equipamento.objects.filter(filtro).order_by("pk").values_list(*_COLUNAS_MAQUINA)


@com_token
def eu(request):
    u = request.user
    return _json(request, {"versao": VERSAO, "usuario": u.get_username(), "nome": u.get_full_name(),
                           "token": request.token_api.nome, "agora": _data(timezone.now()),
                           "monitor_intervalo_minutos": settings.MONITOR_INTERVALO_MINUTOS})


@com_token
def indice(request):
    """Tudo o que a busca e as telas básicas precisam, de uma vez."""
    return _json(request, {
        "versao": VERSAO,
        "setores": _tabela(["id", "nome"], Setor.objects.order_by("pk").values_list("pk", "nome")),
        "pessoas": _tabela(CAMPOS_PESSOA, _linhas_pessoas()),
        "maquinas": _tabela(CAMPOS_MAQUINA, _linhas_maquinas()),
        "vinculos": _tabela(["maquina", "pessoa"], Vinculo.objects.order_by("equipamento_id", "pessoa_id")
                            .values_list("equipamento_id", "pessoa_id")),
        "manutencoes": _tabela(["id", "maquina", "data", "categoria", "tipo", "descricao"],
                               Manutencao.objects.order_by("pk").values_list(
                                   "pk", "equipamento_id", "data", "categoria", "tipo", "descricao")),
    }, etag=True)


def _colunas_status():
    return ["equipamento_id", *CAMPOS_STATUS[1:]]


@com_token
def status(request):
    """Status de rede gravado pelo serviço monitor. Separado do índice porque muda a cada ciclo."""
    return _json(request, {
        "versao": VERSAO, "monitor_intervalo_minutos": settings.MONITOR_INTERVALO_MINUTOS,
        "status": _tabela(CAMPOS_STATUS, StatusRede.objects.order_by("equipamento_id")
                          .values_list(*_colunas_status())),
    }, etag=True)


def _registro(h):
    if h.importacao_id:
        return f"planilha (importação #{h.importacao_id})"
    texto = h.get_origem_display().lower()
    return f"{texto} por {h.usuario}" if h.usuario else texto


def _historico(linhas):
    return [{"pessoa": h.pessoa_id, "pessoa_nome": h.pessoa_nome, "maquina": h.equipamento_id,
             "hostname": h.equipamento.hostname,
             "maquina_descricao": " ".join(p for p in (h.equipamento.tipo, h.equipamento.modelo) if p),
             "inicio": _data(h.inicio), "fim": _data(h.fim), "inicio_desconhecido": h.inicio_desconhecido,
             "registro": _registro(h)} for h in linhas]


@com_token
def maquina(request, pk):
    obj = Equipamento.objects.select_related("status_rede").filter(pk=pk).first()
    if not obj:
        return erro(404, "Máquina não encontrada.")
    linha = _linhas_maquinas(Q(pk=pk)).first()
    status_ = None
    if st := getattr(obj, "status_rede", None):
        status_ = {campo: _data(getattr(st, campo)) for campo in CAMPOS_STATUS[1:]}
        limite = timezone.now() - timedelta(minutes=max(1, settings.MONITOR_INTERVALO_MINUTOS) * 3)
        status_["desatualizado"] = bool(st.ultima_verificacao and st.ultima_verificacao < limite)
    repetidos = Q(pk__in=[])
    if obj.numero_serie:
        repetidos |= Q(numero_serie__iexact=obj.numero_serie)
    if obj.mac:
        repetidos |= Q(mac__iexact=obj.mac)
    return _json(request, {
        "versao": VERSAO,
        "maquina": dict(zip(CAMPOS_MAQUINA, [_data(v) for v in linha])),
        "origem": obj.get_origem_display(), "atualizado_em": _data(obj.atualizado_em),
        "status": status_,
        "eventos": [[_data(q), o, m] for q, o, m in EventoStatus.objects.filter(equipamento_id=pk)
                    .values_list("quando", "online", "metodo")[:20]],
        "historico_uso": _historico(HistoricoUso.objects.filter(equipamento_id=pk)
                                    .select_related("equipamento", "usuario")),
        "homonimos": list(Equipamento.objects.filter(hostname__iexact=obj.hostname).exclude(pk=pk)
                          .values_list("pk", flat=True)),
        "repetidos": list(Equipamento.objects.filter(repetidos).exclude(pk=pk).values_list("pk", flat=True)),
    })


@com_token
def pessoa(request, pk):
    obj = Pessoa.objects.filter(pk=pk).first()
    if not obj:
        return erro(404, "Pessoa não encontrada.")
    return _json(request, {
        "versao": VERSAO,
        "pessoa": dict(zip(CAMPOS_PESSOA, next(_linhas_pessoas(Q(pk=pk))))),
        "origem": obj.get_origem_display(), "atualizado_em": _data(obj.atualizado_em),
        "email_planilha": obj.email_original,
        "apelidos": [{"nome": a.nome_planilha, "status": a.get_status_display()} for a in obj.apelidos.all()],
        "historico_uso": _historico(HistoricoUso.objects.filter(pessoa_id=pk)
                                    .select_related("equipamento", "usuario")),
    })
