"""Cache em disco + sincronização em segundo plano. Nenhuma chamada de rede roda na thread da interface."""
import gzip
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal

from .api import Cliente, ErroApi
from .config import PASTA_DADOS, ler_token
from .dados import Indice

log = logging.getLogger(__name__)
CACHE = PASTA_DADOS / "cache.json.gz"


class Sincronizador(QObject):
    indice_pronto = Signal(object)  # Indice
    estado = Signal(str, bool)  # texto para o rodapé, ok?
    detalhe_pronto = Signal(str, int, object, str)  # tipo, id, dados (ou None), erro
    medicao = Signal(str, float)  # nome, ms

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.cache = {}
        self.indice = None
        self.ultimo_erro = ""
        self._trava = threading.Lock()
        self._detalhes = ThreadPoolExecutor(max_workers=3, thread_name_prefix="detalhe")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.sincronizar)
        self.aplicar_intervalo()

    def aplicar_intervalo(self):
        self._timer.start(max(1, int(self.config.intervalo_minutos)) * 60_000)

    # ----- início -----

    def iniciar(self):
        """Carrega o cache (para já abrir com dados) e depois sincroniza, tudo em segundo plano."""
        threading.Thread(target=self._iniciar, name="inicio", daemon=True).start()

    def _iniciar(self):
        inicio = time.perf_counter()
        try:
            with gzip.open(CACHE, "rt", encoding="utf-8") as f:
                cache = json.load(f)
            if cache.get("servidor") == self.config.url and cache.get("indice"):
                self.cache = cache
                self._publicar(Indice(cache["indice"], cache.get("status")))
                self.medicao.emit("cache", (time.perf_counter() - inicio) * 1000)
                self.estado.emit(self._texto_dados(), True)
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("cache ilegível; será recriado")
        self._sincronizar()

    def _publicar(self, indice):
        self.indice = indice
        self.indice_pronto.emit(indice)

    def descartar_cache(self):
        """Servidor trocado: o cache antigo não vale mais."""
        self.cache = {}
        CACHE.unlink(missing_ok=True)

    # ----- sincronização -----

    def sincronizar(self):
        threading.Thread(target=self._sincronizar, name="sincronizacao", daemon=True).start()

    def _sincronizar(self):
        if not self._trava.acquire(blocking=False):
            return  # já há uma em andamento
        try:
            url = self.config.url
            if not url:
                self.estado.emit("Configure o servidor (ícone de engrenagem).", False)
                return
            self.estado.emit("Sincronizando…", True)
            cliente = Cliente(url, ler_token(url))
            inicio = time.perf_counter()
            mesmo_servidor = self.cache.get("servidor") == url
            r_indice = cliente.get("indice/", self.cache.get("etag_indice") if mesmo_servidor else None)
            r_status = cliente.get("status/", self.cache.get("etag_status") if mesmo_servidor else None)
            mudou = r_indice.status == 200 or r_status.status == 200
            if mudou:
                novo = {"servidor": url,
                        "indice": r_indice.dados if r_indice.status == 200 else self.cache["indice"],
                        "etag_indice": r_indice.etag,
                        "status": r_status.dados if r_status.status == 200 else self.cache.get("status"),
                        "etag_status": r_status.etag}
                t = time.perf_counter()
                indice = Indice(novo["indice"], novo["status"])
                self.medicao.emit("montar_indice", (time.perf_counter() - t) * 1000)
                self.cache = novo
                self._publicar(indice)
            self.cache["sincronizado_em"] = datetime.now().isoformat(timespec="seconds")
            self._gravar_cache()
            total = (time.perf_counter() - inicio) * 1000
            self.medicao.emit("sincronizacao", total)
            log.info("sincronização %.0f ms: índice %s (%d B, %.0f ms), status %s (%d B, %.0f ms)", total,
                     r_indice.status, r_indice.bytes_rede, r_indice.ms, r_status.status, r_status.bytes_rede,
                     r_status.ms)
            self.ultimo_erro = ""
            self.estado.emit(self._texto_dados(), True)
        except ErroApi as e:
            self.ultimo_erro = str(e)
            log.warning("sincronização falhou: %s", e)
            self.estado.emit(self._texto_dados(erro=True), False)
        except Exception as e:
            self.ultimo_erro = str(e)
            log.exception("sincronização falhou")
            self.estado.emit(self._texto_dados(erro=True), False)
        finally:
            self._trava.release()

    def _gravar_cache(self):
        PASTA_DADOS.mkdir(parents=True, exist_ok=True)
        temporario = CACHE.with_suffix(".tmp")
        with gzip.open(temporario, "wt", encoding="utf-8", compresslevel=5) as f:
            json.dump(self.cache, f, ensure_ascii=False, separators=(",", ":"))
        temporario.replace(CACHE)

    def _texto_dados(self, erro=False):
        quando = self.cache.get("sincronizado_em")
        if not quando:
            return "Sem dados: " + (self.ultimo_erro or "aguardando a primeira sincronização.")
        momento = datetime.fromisoformat(quando)
        hora = momento.strftime("%H:%M") if momento.date() == datetime.now().date() else \
            momento.strftime("%d/%m %H:%M")
        return f"Dados de {hora} · servidor indisponível" if erro else f"Atualizado às {hora}"

    # ----- detalhe sob demanda -----

    def carregar_detalhe(self, tipo, pk):
        caminho = {"pessoa": f"pessoas/{pk}/", "maquina": f"maquinas/{pk}/"}.get(tipo)
        if caminho:
            self._detalhes.submit(self._detalhe, tipo, pk, caminho)

    def _detalhe(self, tipo, pk, caminho):
        try:
            url = self.config.url
            r = Cliente(url, ler_token(url), timeout=8).get(caminho)
            self.detalhe_pronto.emit(tipo, pk, r.dados, "")
        except ErroApi as e:
            self.detalhe_pronto.emit(tipo, pk, None, str(e))
        except Exception as e:
            log.exception("detalhe")
            self.detalhe_pronto.emit(tipo, pk, None, str(e))
