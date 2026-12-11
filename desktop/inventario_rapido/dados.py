"""Índice em memória e busca. Mesmas regras de pontuação da busca do site (inventario/busca.py).

Tudo aqui é Python puro + rapidfuzz, sem Qt: pode ser montado numa thread e testado isoladamente.
"""
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from rapidfuzz import fuzz, process

TIPOS = [("pessoa", "Pessoas"), ("maquina", "Máquinas"), ("setor", "Setores"), ("manutencao", "Manutenções")]
MAX_TERMOS = 6
_PALAVRA = re.compile(r"[a-z0-9]+")


def _sem_marcas(c):
    return "".join(x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x)).lower()


def normalizar(texto):
    return "".join(_sem_marcas(c) for c in texto or "")


def normalizar_com_mapa(texto):
    """(texto normalizado, posição no original de cada caractere normalizado) para destacar o trecho."""
    norm, mapa = [], []
    for i, c in enumerate(texto or ""):
        for x in _sem_marcas(c):
            norm.append(x)
            mapa.append(i)
    return "".join(norm), mapa


def trechos(texto, termos):
    """Intervalos [(início, fim)] do texto original onde aparecem os termos (já normalizados)."""
    if not texto or not termos:
        return []
    norm, mapa = normalizar_com_mapa(texto)
    achados = []
    for termo in termos:
        i = norm.find(termo)
        while i >= 0 and termo:
            achados.append((mapa[i], mapa[i + len(termo) - 1] + 1))
            i = norm.find(termo, i + len(termo))
    achados.sort()
    unidos = []
    for ini, fim in achados:
        if unidos and ini <= unidos[-1][1]:
            unidos[-1] = (unidos[-1][0], max(fim, unidos[-1][1]))
        else:
            unidos.append((ini, fim))
    return unidos


def termos_da_consulta(consulta):
    return normalizar(consulta)[:100].split()[:MAX_TERMOS]


@dataclass(slots=True)
class Campo:
    rotulo: str
    valor: str
    norm: str
    peso: int


@dataclass(slots=True)
class Registro:
    tipo: str
    id: int
    campos: list
    blob: str  # todos os valores normalizados, para descartar rápido quem não contém o termo


@dataclass(slots=True)
class Resultado:
    registro: Registro
    pontos: float
    rotulo: str  # campo que deu match
    valor: str
    aproximado: bool


def _tabela(bloco):
    campos = bloco["campos"]
    return [dict(zip(campos, linha)) for linha in bloco["linhas"]]


class Indice:
    """Dados do servidor organizados para busca e navegação. Imutável depois de montado."""

    def __init__(self, bruto, status=None):
        self.setores = {s["id"]: s for s in _tabela(bruto["setores"])}
        self.pessoas = {p["id"]: p for p in _tabela(bruto["pessoas"])}
        self.maquinas = {m["id"]: m for m in _tabela(bruto["maquinas"])}
        self.manutencoes = {m["id"]: m for m in _tabela(bruto["manutencoes"])}
        self.status = {s["id"]: s for s in _tabela(status["status"])} if status else {}
        self.maquinas_da_pessoa = defaultdict(list)
        self.pessoas_da_maquina = defaultdict(list)
        for maquina_id, pessoa_id in bruto["vinculos"]["linhas"]:
            if maquina_id in self.maquinas and pessoa_id in self.pessoas:
                self.maquinas_da_pessoa[pessoa_id].append(maquina_id)
                self.pessoas_da_maquina[maquina_id].append(pessoa_id)
        self.pessoas_do_setor = defaultdict(list)
        self.maquinas_do_setor = defaultdict(list)
        for p in self.pessoas.values():
            self.pessoas_do_setor[p["setor"]].append(p["id"])
        for m in self.maquinas.values():
            self.maquinas_do_setor[m["setor"]].append(m["id"])
        self.manutencoes_da_maquina = defaultdict(list)
        for m in sorted(self.manutencoes.values(), key=lambda m: m["data"] or "", reverse=True):
            self.manutencoes_da_maquina[m["maquina"]].append(m["id"])
        self._montar_registros()

    # ----- montagem -----

    def nome_setor(self, setor_id):
        s = self.setores.get(setor_id)
        return s["nome"] if s else ""

    def _campos(self, tipo, o):
        """(rótulo, valor, peso) como em inventario/busca.py."""
        if tipo == "pessoa":
            yield "Nome", o["nome"], 10
            if o["matricula"]:
                yield "Matrícula", o["matricula"], 10
                digitos = re.sub(r"\D", "", o["matricula"])
                yield "Matrícula", digitos, 8
                yield "Matrícula", digitos.lstrip("0"), 8
            yield "Matrícula na planilha", o["matricula_planilha"], 8
            yield "E-mail", o["email"], 8
            yield "Login", o["login"], 8
            for apelido in o["apelidos"]:
                yield "Apelido na planilha", apelido, 6
            yield "Cargo", o["cargo"], 4
            yield "Setor", self.nome_setor(o["setor"]), 3
            for m in self.maquinas_da_pessoa.get(o["id"], []):
                yield "Máquina", self.maquinas[m]["hostname"], 3
            yield "Observações", o["observacoes"], 2
        elif tipo == "maquina":
            yield "Nome da máquina", o["hostname"], 10
            yield "Patrimônio", o["patrimonio"], 10
            yield "Número de série", o["numero_serie"], 9
            mac = o["mac"] or ""
            yield "Endereço MAC", mac, 8
            yield "Endereço MAC", mac.replace(":", "").replace("-", ""), 7
            yield "Endereço MAC", mac.replace(":", "-"), 7
            yield "IP", o["ip"], 9
            st = self.status.get(o["id"])
            if st and st["ip_resolvido"] and st["ip_resolvido"] != o["ip"]:
                yield "IP resolvido", st["ip_resolvido"], 8
            for p in self.pessoas_da_maquina.get(o["id"], []):
                yield "Usuário", self.pessoas[p]["nome"], 6
            yield "Usuário na planilha", o["usuario_planilha"], 4
            yield "Setor", self.nome_setor(o["setor"]), 3
            for rotulo, chave in (("Tipo", "tipo"), ("Marca", "marca"), ("Modelo", "modelo"),
                                  ("Propriedade", "propriedade"), ("Situação", "situacao"),
                                  ("Observações", "observacoes")):
                yield rotulo, o[chave], 3
            if o["memoria_gb"]:
                yield "Memória", f"{o['memoria_gb']}GB", 3
        elif tipo == "setor":
            yield "Nome", o["nome"], 7
        elif tipo == "manutencao":
            maquina = self.maquinas.get(o["maquina"])
            yield "Máquina", maquina["hostname"] if maquina else "", 2
            yield "Categoria", o["categoria"], 3
            yield "Tipo", o["tipo"], 3
            yield "Descrição", o["descricao"], 3
            if o["data"]:
                yield "Data", data_br(o["data"]), 2

    def _montar_registros(self):
        self.registros = []
        self.por_chave = {}
        palavras = defaultdict(set)
        for tipo, colecao in (("pessoa", self.pessoas), ("maquina", self.maquinas),
                              ("setor", self.setores), ("manutencao", self.manutencoes)):
            for o in colecao.values():
                campos, vistos = [], set()
                for rotulo, valor, peso in self._campos(tipo, o):
                    valor = str(valor or "").strip()
                    norm = normalizar(valor)
                    if valor and (rotulo, norm) not in vistos:
                        vistos.add((rotulo, norm))
                        campos.append(Campo(rotulo, valor, norm, peso))
                indice = len(self.registros)
                registro = Registro(tipo, o["id"], campos, "\n".join(c.norm for c in campos))
                self.registros.append(registro)
                self.por_chave[(tipo, o["id"])] = registro
                for c in campos:
                    for palavra in _PALAVRA.findall(c.norm):
                        if len(palavra) >= 3:
                            palavras[palavra].add(indice)
        self._vocabulario = list(palavras)
        self._registros_da_palavra = [palavras[p] for p in self._vocabulario]

    # ----- busca -----

    def _achados(self, termo, aproximado):
        """{índice do registro: (pontos, rótulo, valor, aproximado)} para um termo."""
        melhores = {}
        for indice, reg in enumerate(self.registros):
            if termo not in reg.blob:
                continue
            melhor = None
            for c in reg.campos:
                i = c.norm.find(termo)
                if i < 0:
                    continue
                if c.norm == termo:
                    base = 100
                elif i == 0:
                    base = 80
                else:
                    base = 55
                    while i >= 0:
                        if not c.norm[i - 1].isalnum():
                            base = 70
                            break
                        i = c.norm.find(termo, i + 1)
                pontos = base + c.peso * 2
                if melhor is None or pontos > melhor[0]:
                    melhor = (pontos, c.rotulo, c.valor, False)
            if melhor:
                melhores[indice] = melhor
        if aproximado:
            # Erros de digitação: palavras parecidas no vocabulário (rapidfuzz, em C).
            # 75 = uma letra trocada ou duas invertidas numa palavra de 4 letras ("jaoo" → "joao").
            for _, _, pos in process.extract(termo, self._vocabulario, scorer=fuzz.ratio,
                                             score_cutoff=75, limit=None):
                palavra = self._vocabulario[pos]
                for indice in self._registros_da_palavra[pos]:
                    if indice in melhores:
                        continue
                    campo = next(c for c in self.registros[indice].campos if palavra in c.norm)
                    melhores[indice] = (20 + campo.peso * 2, campo.rotulo, campo.valor, True)
        return melhores

    def _termo(self, termo):
        achados = self._achados(termo, False)
        tem_digito = any(c.isdigit() for c in termo)
        # Códigos (IN0176, séries, IPs) só usam aproximação quando nada contém o texto digitado.
        if len(termo) >= 4 and (not tem_digito or not achados):
            achados = self._achados(termo, True)
        return achados

    def buscar(self, consulta):
        """[(tipo, título do grupo, [Resultado])], grupos ordenados pelo melhor resultado."""
        termos = termos_da_consulta(consulta)
        frase = " ".join(termos)
        if len(frase) < 2:
            return []
        if len(termos) > 1:
            por_termo = [self._termo(t) for t in termos]
            comuns = set(por_termo[0]).intersection(*por_termo[1:])
            combinados = {}
            for indice in comuns:
                achados = [a[indice] for a in por_termo]
                melhor = max(achados, key=lambda x: x[0])
                media = sum(x[0] for x in achados) / len(achados)
                combinados[indice] = (media, melhor[1], melhor[2], any(x[3] for x in achados))
            # A frase inteira num único campo vale mais.
            for indice, achado in self._achados(frase, False).items():
                combinados[indice] = (achado[0] + 40, *achado[1:])
        else:
            combinados = self._termo(frase)

        grupos = []
        for tipo, titulo in TIPOS:
            itens = [Resultado(self.registros[i], *v) for i, v in combinados.items()
                     if self.registros[i].tipo == tipo]
            if itens:
                itens.sort(key=lambda r: (-r.pontos, self.titulo(r.registro.tipo, r.registro.id).lower()))
                grupos.append((tipo, titulo, itens))
        grupos.sort(key=lambda g: -g[2][0].pontos)
        return grupos

    # ----- apresentação -----

    def titulo(self, tipo, pk):
        if tipo == "pessoa":
            return self.pessoas[pk]["nome"]
        if tipo == "maquina":
            return self.maquinas[pk]["hostname"]
        if tipo == "setor":
            return self.setores[pk]["nome"]
        if tipo == "manutencao":
            m = self.manutencoes[pk]
            maquina = self.maquinas.get(m["maquina"])
            return f"Manutenção · {maquina['hostname'] if maquina else '?'}"
        return ""

    def existe(self, tipo, pk):
        return (tipo, pk) in self.por_chave

    def resumo(self):
        return f"{len(self.pessoas)} pessoas · {len(self.maquinas)} máquinas · {len(self.setores)} setores"


def data_br(valor):
    """'2026-12-09T14:32:00-03:00' → '09/12/2026 14:32'; '2026-12-09' → '09/12/2026'."""
    if not valor:
        return ""
    d = valor[:10].split("-")
    texto = f"{d[2]}/{d[1]}/{d[0]}" if len(d) == 3 else valor
    if len(valor) > 10 and valor[11:16] != "00:00":
        texto += " " + valor[11:16]
    return texto
