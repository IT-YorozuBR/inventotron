"""Importação idempotente. A prévia e a gravação usam o mesmo código: a prévia
roda tudo dentro de uma transação e desfaz no final."""
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from . import busca, historico, leitura, normalizar as nz
from .models import (ApelidoPessoa, Equipamento, Importacao, ImportacaoOcorrencia, Manutencao,
                     Origem, Pessoa, Setor, Vinculo)
from .pessoas import reatribuir, sugerir
from .signals import sem_indexacao

Status = ApelidoPessoa.Status

# Textos da coluna "Usuário" que não representam ninguém (ficam só no campo de texto da máquina)
SEM_PESSOA = {"servidor", "vm fortianalyzer", "japao", "antigo vitoria"}
GENERICAS = {"qualidade", "logistica", "manutencao", "portaria yorozu", "portaria"}
CONTAS_DE_SISTEMA = {"administrador", "administrator"}

CAMPOS_PESSOA = ["matricula", "matricula_original", "nome", "login", "email", "cargo", "setor", "tipo", "ativo"]
CAMPOS_EQUIPAMENTO = ["hostname", "patrimonio", "tipo", "marca", "modelo", "numero_serie", "mac", "memoria_gb",
                      "propriedade", "situacao", "setor", "ip", "observacoes", "data_aquisicao",
                      "usuario_planilha", "ativo"]


def _valor(obj, campo):
    if campo == "ativo":
        return "sim" if obj.ativo else "não"
    v = getattr(obj, campo)
    return "" if v is None else str(v)


def foto(obj):
    campos = CAMPOS_EQUIPAMENTO if isinstance(obj, Equipamento) else CAMPOS_PESSOA
    dados = {str(obj._meta.get_field(c).verbose_name): _valor(obj, c) for c in campos}
    if isinstance(obj, Equipamento):
        dados["usuários vinculados"] = ", ".join(sorted(str(v.pessoa) for v in
                                                        Vinculo.objects.filter(equipamento=obj).select_related("pessoa")))
        dados["manutenções"] = str(Manutencao.objects.filter(equipamento=obj).count())
    return dados


class Execucao:
    def __init__(self):
        self.antes = {}  # (modelo, pk) -> foto antes da primeira mudança
        self.novos = set()
        self.ocorrencias = []
        self.ausentes = []
        self.manutencoes_novas = 0
        self.setores_novos = []
        self.vistos_equipamentos = set()
        self.vistos_pessoas = set()
        self.pessoas_usuarias = set()  # citadas na planilha de equipamentos
        self.ignoradas = []

    # ----- registro de mudanças -----
    def tocar(self, obj):
        chave = (type(obj), obj.pk)
        if chave not in self.antes and chave not in self.novos:
            self.antes[chave] = foto(type(obj).objects.get(pk=obj.pk))

    def anotar(self, aba, linha, gravidade, motivo, conteudo=""):
        self.ocorrencias.append({"arquivo": aba.arquivo, "aba": aba.nome, "linha": linha,
                                 "gravidade": gravidade, "motivo": motivo[:500], "conteudo": conteudo[:500]})

    def setor(self, valor):
        nome = nz.nome_setor(valor)
        if not nome:
            return None
        obj, novo = Setor.objects.get_or_create(chave=nz.sem_acento(nome), defaults={"nome": nome})
        if novo:
            self.setores_novos.append(nome)
        return obj

    def salvar(self, obj, valores, presente=True):
        """Aplica valores não vazios (célula vazia não apaga) e grava se algo mudou."""
        if obj.pk:
            self.tocar(obj)
        mudou = False
        for campo, valor in valores.items():
            if valor in (None, ""):
                continue
            limite = obj._meta.get_field(campo).max_length
            if limite and isinstance(valor, str):
                valor = valor[:limite]
            if getattr(obj, campo) != valor:
                setattr(obj, campo, valor)
                mudou = True
        if not obj.pk:
            obj.origem = Origem.PLANILHA
            obj.save()
            self.novos.add((type(obj), obj.pk))
        else:
            if presente and (obj.origem != Origem.PLANILHA or not obj.ativo):
                obj.origem, obj.ativo, obj.ausente_desde = Origem.PLANILHA, True, None
                mudou = True
            if mudou:
                obj.save()
        return obj

    # ----- colaboradores -----
    def colaboradores(self, aba):
        vistas = {}
        for numero, d in aba.linhas:
            mat, nome = nz.matricula(d.get("matricula")), nz.nome_proprio(d.get("nome"))
            conteudo = f"{mat} {nome}".strip()
            if not mat or not nome:
                self.anotar(aba, numero, "erro", "matrícula ou nome vazio", conteudo)
                continue
            if len(mat) > 30:
                self.anotar(aba, numero, "erro", "matrícula longa demais", conteudo)
                continue
            if mat in vistas:
                self.anotar(aba, numero, "erro", f"matrícula repetida (já está na linha {vistas[mat]})", conteudo)
                continue
            vistas[mat] = numero
            pessoa = Pessoa.objects.filter(matricula=mat).first() or Pessoa(matricula=mat)
            self.salvar(pessoa, {"nome": nome, "matricula_original": nz.texto(d.get("matricula")),
                                 "cargo": nz.texto(d.get("cargo"))})
            self.vistos_pessoas.add(pessoa.pk)

    # ----- equipamentos -----
    def ler_equipamento(self, aba, numero, d):
        hostname = nz.texto(d.get("hostname"))
        conteudo = " | ".join(nz.texto(d.get(c)) for c in ("hostname", "numero_serie", "usuario"))
        if not hostname:
            self.anotar(aba, numero, "erro", "nome da máquina vazio", conteudo)
            return None
        if len(hostname) > 100:
            self.anotar(aba, numero, "erro", "nome da máquina longo demais", conteudo)
            return None
        v = {"hostname": hostname if " " in hostname else hostname.upper()}
        for campo in ("tipo", "marca", "modelo", "propriedade", "situacao", "observacoes", "patrimonio"):
            v[campo] = nz.texto(d.get(campo))
        v["numero_serie"] = nz.texto(d.get("numero_serie")).upper()[:80]
        for campo, origem, funcao, rotulo in (("mac", "mac", nz.mac, "MAC"),
                                              ("memoria_gb", "memoria", nz.memoria_gb, "memória"),
                                              ("ip", "ip", nz.ip, "IP")):
            v[campo], ok = funcao(d.get(origem))
            if not ok:
                self.anotar(aba, numero, "aviso",
                            f"valor inválido em {rotulo}, campo ignorado: {nz.texto(d.get(origem))}", conteudo)
        aquisicao, ok = nz.data_hora(d.get("data_aquisicao"))
        v["data_aquisicao"] = aquisicao.date() if aquisicao else None
        if not ok:
            self.anotar(aba, numero, "aviso", "data de aquisição inválida", conteudo)
        data_man, ok = nz.data_hora(d.get("man_data"))
        if not ok:
            self.anotar(aba, numero, "aviso", "data de manutenção inválida", conteudo)
        man = {"data": timezone.make_aware(data_man) if data_man else None,
               "categoria": nz.texto(d.get("man_categoria"))[:40], "tipo": nz.texto(d.get("man_tipo"))[:40],
               "descricao": nz.texto(d.get("man_descricao"))}
        return {"linha": numero, "aba": aba, "v": v, "man": man if any(man.values()) else None,
                "setor": nz.texto(d.get("setor"))[:100], "usuario": nz.texto(d.get("usuario"))[:200],
                "email": nz.texto(d.get("email")), "conteudo": conteudo, "obj": None}

    def usuarios_da_linha(self, r):
        """Transforma as células Usuário/Email em referências a pessoas."""
        aba, numero, usuario, bruto = r["aba"], r["linha"], r["usuario"], r["email"]
        if nz.sem_acento(usuario) in SEM_PESSOA:
            return []
        if "/" in usuario:
            self.anotar(aba, numero, "aviso", "vários usuários na mesma célula: vinculados separadamente", usuario)
            partes = [(p.strip(), p.strip()) for p in usuario.split("/") if p.strip()]
        else:
            partes = [(usuario, bruto)]
        refs = []
        for nome, valor_email in partes:
            endereco, login, problema = nz.email(valor_email)
            if problema:
                self.anotar(aba, numero, "aviso", problema, r["conteudo"])
            if "@" in nome or ("." in nome and nz.LOGIN.fullmatch(nome.lower())):
                # A célula de nome traz um login.
                do_nome, login_nome, _ = nz.email(nome)
                login, endereco = login or login_nome, endereco or do_nome
                nome = ""
            if login in CONTAS_DE_SISTEMA:
                continue
            generica = nz.sem_acento(nome) in GENERICAS
            chave = nz.sem_acento(nome) if generica else (nz.sem_acento(login) or nz.sem_acento(nome))
            if not chave:
                continue
            refs.append({"chave": chave[:150], "nome": nz.nome_proprio(nome), "login": login, "email": endereco,
                         "email_original": valor_email if endereco else "", "setor": r["setor"],
                         "generica": generica, "texto": (nome or login)[:150]})
        return refs

    def resolver_pessoas(self, linhas):
        refs = {}
        for r in linhas:
            r["refs"] = self.usuarios_da_linha(r)
            for ref in r["refs"]:
                atual = refs.setdefault(ref["chave"], dict(ref, linha=r["linha"], aba=r["aba"]))
                for campo in ("nome", "login", "email", "email_original", "setor"):
                    if not atual[campo]:
                        atual[campo] = ref[campo]
                    elif campo == "setor" and ref[campo] and nz.sem_acento(ref[campo]) != nz.sem_acento(atual[campo]):
                        self.anotar(r["aba"], r["linha"], "aviso",
                                    f"{ref['chave']} aparece em setores diferentes; mantido {atual[campo]}")
        colaboradores = list(Pessoa.objects.filter(matricula__isnull=False, ativo=True))
        apelidos = {}
        preenchidas = set()
        for chave, ref in refs.items():
            apelido = ApelidoPessoa.objects.filter(chave=chave).first()
            apelidos[chave] = apelido = self.resolver_um(ref, apelido, colaboradores)
            pessoa = Pessoa.objects.get(pk=apelido.pessoa_id)
            valores = {"login": ref["login"], "email": ref["email"], "email_original": ref["email_original"],
                       "setor": self.setor(ref["setor"])}
            if not pessoa.matricula:
                valores["nome"] = ref["nome"]
            # Pessoa com mais de um apelido: o segundo só completa o que faltar, sem alternar valores.
            if pessoa.pk in preenchidas:
                valores = {c: v for c, v in valores.items() if not getattr(pessoa, c)}
            preenchidas.add(pessoa.pk)
            # Quem tem matrícula só é (re)ativado pela lista de colaboradores.
            self.salvar(pessoa, valores, presente=not pessoa.matricula)
            self.pessoas_usuarias.add(pessoa.pk)
            if not pessoa.matricula:
                self.vistos_pessoas.add(pessoa.pk)
            elif not pessoa.ativo:
                self.anotar(ref["aba"], ref["linha"], "aviso",
                            f"{ref['texto']}: {pessoa} usa máquina mas não está na lista de colaboradores")
            if apelido.status == Status.PENDENTE:
                self.anotar(ref["aba"], ref["linha"], "aviso",
                            f"{ref['texto']}: vínculo com colaborador precisa de confirmação")
            elif apelido.status == Status.CONFERIR:
                self.anotar(ref["aba"], ref["linha"], "aviso", f"{ref['texto']}: vinculado a {pessoa}, conferir")
        return apelidos

    def resolver_um(self, ref, apelido, colaboradores):
        if apelido and (apelido.status == Status.CONFIRMADO or apelido.pessoa.matricula):
            return apelido
        if ref["generica"]:
            if apelido:
                return apelido
            pessoa = self.salvar(Pessoa(tipo=Pessoa.Tipo.GENERICA), {"nome": ref["nome"]})
            return ApelidoPessoa.objects.create(chave=ref["chave"], nome_planilha=ref["texto"],
                                                pessoa=pessoa, status=Status.AUTOMATICO)
        status, pessoa, candidatos = sugerir(ref["nome"], ref["login"], colaboradores)
        candidatos = [p.matricula for p in candidatos]
        if apelido:
            # Pendente de antes: se a lista de colaboradores agora resolve, unifica.
            if pessoa:
                self.tocar(pessoa)
                reatribuir(apelido, pessoa, status)
            elif apelido.candidatos != candidatos:
                apelido.candidatos = candidatos
                apelido.save()
            return apelido
        if not pessoa:
            pessoa = self.salvar(Pessoa(), {"nome": ref["nome"] or ref["login"]})
        return ApelidoPessoa.objects.create(chave=ref["chave"], nome_planilha=ref["texto"], pessoa=pessoa,
                                            status=status, candidatos=candidatos)

    def casar_equipamentos(self, linhas):
        """Chave natural: nome da máquina; nomes repetidos são separados por série e depois MAC."""
        por_nome = defaultdict(list)
        for r in linhas:
            por_nome[r["v"]["hostname"].lower()].append(r)
        validas = []
        for nome, grupo in por_nome.items():
            vistos, unicas = {}, []
            for r in grupo:
                ident = (r["v"]["numero_serie"], r["v"]["mac"])
                if ident in vistos:
                    self.anotar(r["aba"], r["linha"], "erro",
                                f"linha repetida: mesmo nome, série e MAC da linha {vistos[ident]}", r["conteudo"])
                    continue
                vistos[ident] = r["linha"]
                unicas.append(r)
            livres = list(Equipamento.objects.filter(hostname__iexact=nome).order_by("pk"))
            for campo in ("numero_serie", "mac"):
                for r in unicas:
                    if r["obj"] or not r["v"][campo]:
                        continue
                    achado = next((e for e in livres if getattr(e, campo).upper() == r["v"][campo]), None)
                    if achado:
                        r["obj"] = achado
                        livres.remove(achado)
            restantes = [r for r in unicas if not r["obj"]]
            if len(unicas) == 1 and restantes and len(livres) == 1:
                restantes[0]["obj"] = livres.pop()
            else:
                for r in restantes:
                    if not r["v"]["numero_serie"] and not r["v"]["mac"]:
                        achado = next((e for e in livres if not e.numero_serie and not e.mac), None)
                        if achado:
                            r["obj"] = achado
                            livres.remove(achado)
            validas += unicas
        return sorted(validas, key=lambda r: (r["aba"].arquivo, r["linha"]))

    def avisar_duplicados(self, linhas):
        for campo, rotulo in (("numero_serie", "número de série"), ("mac", "MAC")):
            grupos = defaultdict(list)
            for r in linhas:
                if r["v"][campo]:
                    grupos[r["v"][campo]].append(r)
            for valor, grupo in grupos.items():
                if len(grupo) > 1:
                    onde = ", ".join(f"{r['v']['hostname']} (linha {r['linha']})" for r in grupo)
                    for r in grupo:
                        self.anotar(r["aba"], r["linha"], "aviso", f"{rotulo} repetido {valor}: {onde}", r["conteudo"])

    def equipamentos(self, abas):
        linhas = [r for aba in abas for n, d in aba.linhas if (r := self.ler_equipamento(aba, n, d))]
        linhas = self.casar_equipamentos(linhas)
        self.avisar_duplicados(linhas)
        # Fotografa as máquinas antes de mexer em pessoas, para a prévia mostrar os usuários antigos.
        for r in linhas:
            if r["obj"]:
                self.tocar(r["obj"])
        apelidos = self.resolver_pessoas(linhas)
        for r in linhas:
            equipamento = r["obj"] or Equipamento()
            if equipamento.pk:
                equipamento.refresh_from_db()
                # O texto do usuário espelha a planilha, mesmo quando fica vazio.
                if equipamento.usuario_planilha != r["usuario"]:
                    equipamento.usuario_planilha = r["usuario"]
                    equipamento.save()
            self.salvar(equipamento, dict(r["v"], setor=self.setor(r["setor"]), usuario_planilha=r["usuario"]))
            self.vistos_equipamentos.add(equipamento.pk)
            self.sincronizar_vinculos(equipamento, [apelidos[ref["chave"]] for ref in r["refs"]])
            if r["man"]:
                _, nova = Manutencao.objects.get_or_create(equipamento=equipamento, **r["man"])
                self.manutencoes_novas += nova

    def sincronizar_vinculos(self, equipamento, apelidos):
        desejados = {}
        for apelido in apelidos:
            apelido.refresh_from_db()
            desejados.setdefault(apelido.pessoa_id, apelido)
        atuais = {v.pessoa_id: v for v in Vinculo.objects.filter(equipamento=equipamento)}
        for pessoa_id, apelido in desejados.items():
            if pessoa_id not in atuais:
                Vinculo.objects.create(equipamento=equipamento, pessoa_id=pessoa_id,
                                       apelido=apelido, origem=Origem.PLANILHA)
        # Os vínculos vindos da planilha espelham a planilha; os manuais ficam.
        for pessoa_id, vinculo in atuais.items():
            if pessoa_id not in desejados and vinculo.origem == Origem.PLANILHA:
                vinculo.delete()

    # ----- ausentes -----
    def marcar_ausentes(self, tipos):
        pessoas = Pessoa.objects.filter(origem=Origem.PLANILHA).exclude(pk__in=self.vistos_pessoas)
        grupos = []
        if "equipamentos" in tipos and self.vistos_equipamentos:
            grupos.append(Equipamento.objects.filter(origem=Origem.PLANILHA)
                          .exclude(pk__in=self.vistos_equipamentos))
            grupos.append(pessoas.filter(matricula__isnull=True))
        if "colaboradores" in tipos:
            grupos.append(pessoas.filter(matricula__isnull=False))
        agora = timezone.now()
        for consulta in grupos:
            for obj in consulta:
                novo = obj.ativo
                if novo:
                    obj.ativo, obj.ausente_desde = False, agora
                    obj.save()
                detalhe = obj.numero_serie if isinstance(obj, Equipamento) else ""
                self.ausentes.append({"tipo": str(obj._meta.verbose_name), "nome": f"{obj} {detalhe}".strip(),
                                      "url": obj.get_absolute_url(), "ja_marcado": not novo})

    # ----- relatório -----
    def relatorio(self, tipos):
        contagem, criados, alterados = {}, [], []
        grupos = ((Equipamento, "equipamentos", self.vistos_equipamentos),
                  (Pessoa, "pessoas", self.vistos_pessoas | self.pessoas_usuarias))
        for modelo, nome, vistos in grupos:
            c = contagem[nome] = {"criados": 0, "atualizados": 0, "sem_mudanca": 0}
            for obj in modelo.objects.filter(pk__in=vistos).order_by("pk"):
                chave = (modelo, obj.pk)
                tipo = str(obj._meta.verbose_name)
                if chave in self.novos:
                    c["criados"] += 1
                    criados.append({"tipo": tipo, "nome": str(obj)})
                    continue
                mudancas = []
                if chave in self.antes:
                    antes = self.antes[chave]
                    mudancas = [{"campo": campo, "de": antes[campo], "para": valor}
                                for campo, valor in foto(obj).items() if antes[campo] != valor]
                if mudancas:
                    c["atualizados"] += 1
                    alterados.append({"tipo": tipo, "nome": str(obj), "mudancas": mudancas})
                else:
                    c["sem_mudanca"] += 1
        graves = Counter(o["gravidade"] for o in self.ocorrencias)
        ordem = lambda x: (x["tipo"], x["nome"])
        return {
            "tipos": sorted(tipos),
            "contagem": contagem,
            "setores_novos": sorted(self.setores_novos),
            "manutencoes_novas": self.manutencoes_novas,
            "criados": sorted(criados, key=ordem),
            "alterados": sorted(alterados, key=ordem),
            "ausentes": sorted(self.ausentes, key=ordem),
            "erros": graves["erro"],
            "avisos": graves["aviso"],
            "abas_ignoradas": self.ignoradas,
        }


def assinatura(relatorio):
    """Resumo do efeito, para garantir que o que será gravado é o que foi mostrado."""
    relevante = {k: relatorio.get(k) for k in ("contagem", "criados", "alterados", "manutencoes_novas", "erros")}
    relevante["ausentes"] = [a["nome"] for a in relatorio.get("ausentes", [])]
    return hashlib.sha256(json.dumps(relevante, sort_keys=True, default=str).encode()).hexdigest()


def processar(arquivos):
    """Aplica os arquivos no banco. Deve ser chamado dentro de uma transação."""
    execucao = Execucao()
    abas = []
    for a in arquivos:
        abas += leitura.ler(Path(a["caminho"]), a["nome"])
    execucao.ignoradas = [f"{a.arquivo} / {a.nome}" for a in abas if not a.tipo]
    tipos = {a.tipo for a in abas if a.tipo and a.linhas}
    if not tipos:
        raise leitura.ErroArquivo(
            "Nenhuma aba reconhecida. Esperado: colunas 'Matrícula' e 'Colaborador', "
            "ou 'Nome da Máquina' e 'Tipo de Equipamento'.")
    # Colaboradores primeiro: os equipamentos se vinculam a eles.
    for aba in abas:
        if aba.tipo == "colaboradores":
            execucao.colaboradores(aba)
    if "colaboradores" in tipos:
        execucao.marcar_ausentes({"colaboradores"})
    equipamentos = [a for a in abas if a.tipo == "equipamentos"]
    if equipamentos:
        execucao.equipamentos(equipamentos)
    execucao.marcar_ausentes(tipos - {"colaboradores"})
    return execucao, execucao.relatorio(tipos)


def _travar():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(7342001)")  # uma importação por vez


def _gravar_ocorrencias(importacao, execucao):
    importacao.ocorrencias.all().delete()
    ImportacaoOcorrencia.objects.bulk_create(
        [ImportacaoOcorrencia(importacao=importacao, **o) for o in execucao.ocorrencias])


def _falhou(importacao, erro):
    Importacao.objects.filter(pk=importacao.pk).update(status=Importacao.Status.FALHOU, erro=str(erro)[:2000])


def simular(importacao):
    try:
        with sem_indexacao(), transaction.atomic():
            _travar()
            execucao, relatorio = processar(importacao.arquivos)
            transaction.set_rollback(True)
    except Exception as e:
        _falhou(importacao, e)
        raise
    with transaction.atomic():
        importacao.relatorio = relatorio
        importacao.status = Importacao.Status.PREVIA
        importacao.save()
        _gravar_ocorrencias(importacao, execucao)
    return relatorio


class PreviaDesatualizada(Exception):
    pass


def aplicar(importacao, conferir=True):
    """Grava tudo numa única transação. Com conferir=True, exige que o resultado
    seja igual ao da prévia mostrada."""
    try:
        with sem_indexacao(), transaction.atomic():
            _travar()
            atual = Importacao.objects.select_for_update().get(pk=importacao.pk)
            if atual.status != Importacao.Status.PREVIA:
                raise PreviaDesatualizada("Esta importação já foi encerrada.")
            with historico.na_importacao(atual):
                execucao, relatorio = processar(atual.arquivos)
            if conferir and assinatura(relatorio) != assinatura(atual.relatorio):
                raise PreviaDesatualizada("Os dados mudaram desde a prévia.")
            atual.relatorio, atual.status = relatorio, Importacao.Status.CONCLUIDA
            atual.concluida_em = timezone.now()
            atual.save()
            _gravar_ocorrencias(atual, execucao)
            busca.reindexar_tudo()
    except PreviaDesatualizada:
        raise
    except Exception as e:
        _falhou(importacao, e)
        raise
    importacao.refresh_from_db()
    return relatorio


def arquivos_da_pasta():
    pasta = settings.DADOS_DIR
    if not pasta.is_dir():
        return []
    return sorted(p for p in pasta.iterdir()
                  if p.suffix.lower() in leitura.EXTENSOES and not p.name.startswith("~$"))


def criar_importacao(origem, caminhos=(), enviados=(), usuario=None):
    """Registra a importação e guarda uma cópia de cada arquivo em ARQUIVOS_DIR."""
    importacao = Importacao.objects.create(origem=origem, usuario=usuario)
    destino = settings.ARQUIVOS_DIR / "importacoes" / f"{timezone.localtime():%Y%m%d-%H%M%S}-{importacao.pk}"
    destino.mkdir(parents=True, exist_ok=True)
    copias = []
    fontes = [(Path(c).name, c) for c in caminhos] + [(Path(f.name).name, f) for f in enviados]
    for nome, fonte in fontes:
        alvo = destino / nome
        n = 1
        while alvo.exists():
            n += 1
            alvo = destino / f"{n}-{nome}"
        if hasattr(fonte, "chunks"):
            with open(alvo, "wb") as saida:
                for parte in fonte.chunks():
                    saida.write(parte)
        else:
            shutil.copyfile(fonte, alvo)
        copias.append({"nome": nome, "caminho": str(alvo),
                       "sha256": hashlib.sha256(alvo.read_bytes()).hexdigest()})
    importacao.arquivos = copias
    importacao.save()
    return importacao
