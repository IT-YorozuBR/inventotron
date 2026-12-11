"""Início do app: instância única, bandeja, atalho global, sincronização."""
import argparse
import getpass
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

INICIO = time.perf_counter()

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QAction, QGuiApplication, QIcon  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon  # noqa: E402

from . import NOME, VERSAO, tema, windows  # noqa: E402
from .config import PASTA_DADOS, Config, gravar_token, ler_token  # noqa: E402

log = logging.getLogger("inventario_rapido")
# Só a versão empacotada mexe no "iniciar com o Windows" (e nunca nas medições, com pasta isolada).
INSTALADO = getattr(sys, "frozen", False) and not os.environ.get("INVENTARIO_RAPIDO_PASTA")


def recurso(nome):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return str(base / "recursos" / nome)


def _configurar_log():
    PASTA_DADOS.mkdir(parents=True, exist_ok=True)
    arquivo = RotatingFileHandler(PASTA_DADOS / "app.log", maxBytes=512_000, backupCount=1, encoding="utf-8")
    arquivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[arquivo])


def _avisar_outra_instancia(nome):
    socket = QLocalSocket()
    socket.connectToServer(nome)
    if socket.waitForConnected(1000):
        socket.write(b"mostrar")
        socket.waitForBytesWritten(1000)
        socket.disconnectFromServer()


class Aplicativo:
    def __init__(self, app, bandeja):
        from .janela import Janela
        from .sincronizacao import Sincronizador

        self.app = app
        self.config = Config.carregar()
        self.sinc = Sincronizador(self.config)
        self.janela = Janela(self.sinc, self.config)
        self.icone = QIcon(recurso("icone.ico"))
        self.janela.setWindowIcon(self.icone)
        self.janela.pedir_configuracoes.connect(self.configurar)
        app.styleHints().colorSchemeChanged.connect(self._tema_mudou)
        self._montar_bandeja()
        self.atalho_ok = self.janela.registrar_atalho(self.config.atalho)
        if not self.atalho_ok:
            self.bandeja.showMessage(NOME, f"O atalho {self.config.atalho} já é usado por outro programa. "
                                           "Troque nas configurações.", QSystemTrayIcon.Warning)
        if INSTALADO:
            windows.definir_inicio_automatico(self.config.iniciar_com_windows)
        self.janela.aquecer()
        self.sinc.iniciar()
        log.info("versão %s iniciada em %.0f ms", VERSAO, (time.perf_counter() - INICIO) * 1000)
        if not self.config.url or not ler_token(self.config.url):
            QTimer.singleShot(0, self.configurar)
        elif not bandeja:
            QTimer.singleShot(0, self.janela.mostrar)

    def _montar_bandeja(self):
        self.bandeja = QSystemTrayIcon(self.icone)
        self.bandeja.setToolTip(f"{NOME} ({self.config.atalho})")
        menu = QMenu()
        self.acao_abrir = QAction(f"Abrir busca\t{self.config.atalho}", menu, triggered=lambda: self.janela.mostrar())
        menu.addAction(self.acao_abrir)
        menu.addAction(QAction("Atualizar dados agora", menu, triggered=self.sinc.sincronizar))
        menu.addAction(QAction("Configurações…", menu, triggered=self.configurar))
        menu.addSeparator()
        menu.addAction(QAction("Sair", menu, triggered=self.app.quit))
        self.menu = menu
        self.bandeja.setContextMenu(menu)
        self.bandeja.activated.connect(
            lambda motivo: self.janela.alternar() if motivo == QSystemTrayIcon.Trigger else None)
        self.bandeja.show()

    def _tema_mudou(self):
        tema.aplicar(self.app)
        self.janela.lista.viewport().update()

    def configurar(self):
        from .configuracoes import Configuracoes

        self.janela.esconder()
        dialogo = Configuracoes(self.config, self.janela.medicoes, INSTALADO)
        dialogo.setWindowIcon(self.icone)
        if not dialogo.exec():
            return
        v = dialogo.valores()
        servidor_mudou = v["servidor"] != self.config.url
        if v["token"]:
            gravar_token(v["servidor"], v["token"])
        self.config.servidor = v["servidor"]
        self.config.atalho = v["atalho"]
        self.config.intervalo_minutos = v["intervalo_minutos"]
        self.config.iniciar_com_windows = v["iniciar_com_windows"]
        self.config.salvar()
        if INSTALADO:
            windows.definir_inicio_automatico(self.config.iniciar_com_windows)
        self.atalho_ok = self.janela.registrar_atalho(self.config.atalho)
        self.acao_abrir.setText(f"Abrir busca\t{self.config.atalho}")
        self.bandeja.setToolTip(f"{NOME} ({self.config.atalho})")
        if not self.atalho_ok:
            self.bandeja.showMessage(NOME, f"O atalho {self.config.atalho} já é usado por outro programa.",
                                     QSystemTrayIcon.Warning)
        self.sinc.aplicar_intervalo()
        if servidor_mudou:
            self.sinc.descartar_cache()
        self.sinc.sincronizar()
        self.janela.mostrar()


def main():
    parser = argparse.ArgumentParser(prog="InventarioRapido")
    parser.add_argument("--bandeja", action="store_true", help="inicia escondido (usado ao iniciar com o Windows)")
    args, _ = parser.parse_known_args()
    _configurar_log()
    nome = f"InventarioRapido-{getpass.getuser()}"
    if not windows.primeira_instancia("Local\\" + nome):
        app = QGuiApplication(sys.argv[:1])  # noqa: F841 (QLocalSocket precisa de uma aplicação)
        _avisar_outra_instancia(nome)
        return 0

    QApplication.setApplicationName(NOME)
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    tema.aplicar(app)

    aplicativo = Aplicativo(app, args.bandeja)
    servidor = QLocalServer()
    QLocalServer.removeServer(nome)
    servidor.listen(nome)

    def conexao():
        socket = servidor.nextPendingConnection()
        socket.readyRead.connect(lambda: (socket.readAll(), aplicativo.janela.mostrar()))

    servidor.newConnection.connect(conexao)
    codigo = app.exec()
    windows.user32.UnregisterHotKey(aplicativo.janela.hwnd, 1)
    return codigo
