"""Leitura de arquivos .xlsx/.csv e reconhecimento do tipo de cada aba pelo cabeçalho."""
import csv
from dataclasses import dataclass

import pandas as pd

from .normalizar import sem_acento, texto

EXTENSOES = {".xlsx", ".csv"}

COLUNAS = {
    "colaboradores": {
        "matricula": ["matricula"],
        "nome": ["colaborador (a)", "colaborador", "colaborador(a)", "nome"],
        "cargo": ["cargo", "funcao"],
        # A data de nascimento é ignorada de propósito (LGPD: sem uso no inventário).
    },
    "equipamentos": {
        "tipo": ["tipo de equipamento"],
        "hostname": ["nome da maquina", "hostname"],
        "marca": ["marca"],
        "mac": ["endereco mac", "mac"],
        "numero_serie": ["numero de serie", "serie"],
        "modelo": ["modelo"],
        "memoria": ["memoria"],
        "propriedade": ["tipo", "propriedade"],
        "situacao": ["status", "situacao"],
        "usuario": ["usuario"],
        "email": ["email", "e-mail"],
        "setor": ["departamento", "setor"],
        "observacoes": ["observacoes"],
        "data_aquisicao": ["data de aquisicao"],
        "man_data": ["data de manutencao"],
        "man_categoria": ["categoria da manutencao"],
        "man_tipo": ["tipo de manutencao"],
        "man_descricao": ["descricao da manutencao"],
        "ip": ["ip", "endereco ip"],
        "patrimonio": ["patrimonio"],
    },
}
OBRIGATORIAS = {"colaboradores": {"matricula", "nome"}, "equipamentos": {"hostname", "tipo"}}


class ErroArquivo(Exception):
    pass


@dataclass
class Aba:
    arquivo: str
    nome: str
    tipo: str  # colaboradores, equipamentos ou "" (ignorada)
    linhas: list  # [(número da linha, {campo: valor})]


def _ler_csv(caminho):
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            with open(caminho, encoding=codificacao, newline="") as f:
                conteudo = f.read()
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("codificação não reconhecida (use UTF-8)")
    primeira = conteudo.split("\n", 1)[0]
    separador = max(";,\t", key=primeira.count)
    return {"CSV": pd.DataFrame(list(csv.reader(conteudo.splitlines(), delimiter=separador)), dtype=object)}


def ler(caminho, nome=None):
    nome = nome or caminho.name
    try:
        if caminho.suffix.lower() == ".csv":
            planilhas = _ler_csv(caminho)
        else:
            # Lê todas as linhas, inclusive as ocultas por filtro.
            planilhas = pd.read_excel(caminho, sheet_name=None, header=None, dtype=object, engine="openpyxl")
    except Exception as e:
        raise ErroArquivo(f"Não foi possível ler {nome}: {e}") from e

    abas = []
    for nome_aba, df in planilhas.items():
        registros = df.values.tolist()
        tipo, mapa = "", {}
        if registros:
            cabecalho = [sem_acento(c) for c in registros[0]]
            for candidato, colunas in COLUNAS.items():
                achadas = {}
                for campo, apelidos in colunas.items():
                    indice = next((cabecalho.index(a) for a in apelidos if a in cabecalho), None)
                    if indice is not None:
                        achadas[campo] = indice
                if OBRIGATORIAS[candidato] <= achadas.keys():
                    tipo, mapa = candidato, achadas
                    break
        linhas = []
        if tipo:
            for numero, valores in enumerate(registros[1:], start=2):
                linha = {campo: valores[i] if i < len(valores) else None for campo, i in mapa.items()}
                if any(texto(v) for v in linha.values()):
                    linhas.append((numero, linha))
        abas.append(Aba(nome, nome_aba.strip(), tipo, linhas))
    return abas
