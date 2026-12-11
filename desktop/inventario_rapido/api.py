"""Cliente HTTP da API do sistema web (somente leitura). Bloqueante: chame fora da thread da interface."""
import gzip
import json
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import VERSAO


class ErroApi(Exception):
    def __init__(self, mensagem, status=None):
        super().__init__(mensagem)
        self.status = status


@dataclass
class Resposta:
    status: int  # 200 ou 304
    dados: dict | None
    etag: str | None
    bytes_rede: int
    ms: float


class Cliente:
    def __init__(self, servidor, token, timeout=15):
        self.base = servidor.rstrip("/") + "/api/v1/"
        self.token = token
        self.timeout = timeout

    def get(self, caminho, etag=None):
        if not self.base.startswith(("http://", "https://")):
            raise ErroApi("Endereço do servidor inválido: use http://... ou https://...")
        if not self.token:
            raise ErroApi("Token não configurado.")
        cabecalhos = {"Authorization": f"Bearer {self.token}", "Accept-Encoding": "gzip",
                      "Accept": "application/json", "User-Agent": f"InventarioRapido/{VERSAO}"}
        if etag:
            cabecalhos["If-None-Match"] = etag
        inicio = time.perf_counter()
        try:
            with urlopen(Request(self.base + caminho, headers=cabecalhos), timeout=self.timeout) as r:
                corpo = r.read()
                tamanho = len(corpo)
                if r.headers.get("Content-Encoding") == "gzip":
                    corpo = gzip.decompress(corpo)
                tipo = r.headers.get("Content-Type", "")
                novo_etag = r.headers.get("ETag")
        except HTTPError as e:
            if e.code == 304:
                return Resposta(304, None, etag, 0, (time.perf_counter() - inicio) * 1000)
            raise ErroApi(_mensagem(e), e.code) from None
        except (URLError, TimeoutError, OSError) as e:
            motivo = getattr(e, "reason", e)
            raise ErroApi(f"Servidor indisponível ({motivo}).") from None
        if "json" not in tipo:
            raise ErroApi("O servidor não respondeu como a API do app desktop. Confira o endereço e se a "
                          "versão do sistema web com a API já foi publicada.")
        return Resposta(200, json.loads(corpo), novo_etag, tamanho, (time.perf_counter() - inicio) * 1000)


def _mensagem(e):
    try:
        corpo = e.read()
        if e.headers.get("Content-Encoding") == "gzip":
            corpo = gzip.decompress(corpo)
        return json.loads(corpo)["erro"]
    except Exception:
        if e.code == 404:
            return "API não encontrada no servidor: publique a versão do sistema web com a API."
        return f"Erro {e.code} do servidor."
