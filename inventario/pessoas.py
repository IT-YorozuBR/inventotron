"""Cruzamento entre os usuários da planilha de equipamentos e a lista de colaboradores."""
import difflib
import re

from django.db import transaction

from .models import ApelidoPessoa, Origem, Pessoa, Vinculo
from .normalizar import PARTICULAS, sem_acento

Status = ApelidoPessoa.Status


def tokens(s):
    return [t for t in re.split(r"[ .]+", sem_acento(s)) if t and t not in PARTICULAS]


def _pontos(nome_tk, login_tk, alvo):
    nome_completo = len(nome_tk) >= 2 and all(len(t) > 1 for t in nome_tk)
    base = nome_tk or login_tk
    if not base or not alvo or alvo[0] != base[0]:
        return 0
    sobrenomes = set(alvo[1:])
    if nome_completo and set(nome_tk) <= set(alvo):
        return 80
    if len(login_tk) >= 2:
        s = login_tk[1]
        if len(s) == 1 and any(t[0] == s for t in sobrenomes):
            pontos = 40
        elif len(s) > 1 and s in sobrenomes:
            pontos = 60
        else:
            return 0
    else:
        pontos = 50 if nome_completo else 20
    if nome_completo:
        return 70 if set(nome_tk[1:]) & sobrenomes else 0
    return pontos


def sugerir(nome, login, colaboradores):
    """Retorna (status, pessoa|None, candidatos). Pessoa só quando o vínculo é seguro o bastante."""
    nome_tk, login_tk = tokens(nome), tokens(login)
    if nome:
        literal = [p for p in colaboradores if sem_acento(p.nome) == sem_acento(nome)]
        if len(literal) == 1:
            return Status.AUTOMATICO, literal[0], []
    if len(nome_tk) >= 2:
        iguais = [p for p in colaboradores if tokens(p.nome) == nome_tk]
        # Com só duas palavras, ignorar "de/da" pode juntar homônimos: pede confirmação.
        if len(iguais) == 1 and len(nome_tk) >= 3:
            return Status.AUTOMATICO, iguais[0], []
        if iguais:
            return Status.PENDENTE, None, iguais
    pontuados = [(_pontos(nome_tk, login_tk, tokens(p.nome)), p) for p in colaboradores]
    melhor = max((n for n, _ in pontuados), default=0)
    candidatos = [p for n, p in pontuados if n == melhor and n > 0]
    if melhor >= 60 and len(candidatos) == 1:
        return Status.CONFERIR, candidatos[0], []
    if not candidatos and len(nome_tk) >= 2:
        candidatos = [
            p for p in colaboradores
            if (alvo := tokens(p.nome)) and alvo[0] == nome_tk[0]
            and any(difflib.SequenceMatcher(None, a, b).ratio() >= 0.8
                    for a in nome_tk[1:] for b in alvo[1:])
        ]
    return Status.PENDENTE, None, candidatos[:8]


@transaction.atomic
def reatribuir(apelido, destino, status=Status.CONFIRMADO):
    """Aponta um apelido (e os vínculos criados por ele) para outra pessoa."""
    antiga = Pessoa.objects.get(pk=apelido.pessoa_id)
    mudou = destino.pk != antiga.pk
    if mudou:
        for vinculo in Vinculo.objects.filter(apelido=apelido):
            if Vinculo.objects.filter(equipamento=vinculo.equipamento, pessoa=destino).exists():
                vinculo.delete()
            else:
                vinculo.pessoa = destino
                vinculo.save()
        if antiga.login and antiga.login == apelido.chave:
            destino.email = destino.email or antiga.email
            destino.email_original = destino.email_original or antiga.email_original
            destino.login = destino.login or antiga.login
            destino.setor = destino.setor or antiga.setor
            destino.save()
            antiga.email = antiga.email_original = antiga.login = ""
            antiga.setor = None
            antiga.save()
    apelido.pessoa = destino
    apelido.status = status
    apelido.candidatos = []
    apelido.save()
    if mudou:
        sobrou = antiga.apelidos.exists() or antiga.vinculos.exists()
        if not antiga.matricula and antiga.origem == Origem.PLANILHA and not sobrou:
            antiga.delete()


@transaction.atomic
def desvincular(apelido):
    """O vínculo sugerido estava errado e a pessoa certa não está na lista."""
    nova = Pessoa.objects.create(nome=apelido.nome_planilha or apelido.chave, origem=Origem.PLANILHA)
    reatribuir(apelido, nova)
