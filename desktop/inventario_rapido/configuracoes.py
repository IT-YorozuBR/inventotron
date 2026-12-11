"""Tela de configurações: servidor, token, atalho, intervalo e início com o Windows."""
import statistics
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QKeySequenceEdit,
                               QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout)

from . import VERSAO, windows
from .api import Cliente, ErroApi
from .config import PASTA_DADOS, ler_token


def _resumo(valores):
    if not valores:
        return "—"
    v = sorted(valores)
    return f"mediana {statistics.median(v):.1f} ms · máx {v[-1]:.1f} ms ({len(v)} medições)"


class Configuracoes(QDialog):
    _resultado_teste = Signal(str, bool)

    def __init__(self, config, medicoes, instalado, parent=None):
        super().__init__(parent, Qt.WindowStaysOnTopHint)
        self.setWindowTitle("Inventário Rápido · Configurações")
        self.setMinimumWidth(560)
        self.config = config
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)

        self.servidor = QLineEdit(config.servidor, placeholderText="http://inventotron.sistemas.yab.local")
        self.servidor.textChanged.connect(self._avisar_http)
        form.addRow("Servidor", self.servidor)
        self.aviso_http = QLabel(objectName="suave", wordWrap=True)
        form.addRow("", self.aviso_http)

        self.token = QLineEdit(echoMode=QLineEdit.Password)
        self.token.setPlaceholderText("token já salvo (deixe vazio para manter)" if ler_token(config.url)
                                      else "itk_…")
        testar = QPushButton("Testar conexão")
        testar.clicked.connect(self._testar)
        linha_token = QHBoxLayout()
        linha_token.addWidget(self.token, 1)
        linha_token.addWidget(testar)
        form.addRow("Token de API", linha_token)
        self.teste = QLabel("Peça o token ao administrador do sistema (python manage.py criar_token <usuário>). "
                            "Ele fica guardado no Gerenciador de Credenciais do Windows.",
                            objectName="suave", wordWrap=True)
        form.addRow("", self.teste)

        self.atalho = QKeySequenceEdit(QKeySequence(config.atalho))
        self.atalho.setMaximumSequenceLength(1)
        form.addRow("Atalho", self.atalho)
        form.addRow("", QLabel("No teclado ABNT2, Ctrl+Alt é o mesmo que AltGr: se o atalho atrapalhar a digitação "
                               "(ex.: AltGr+Q = /), escolha outro, como Ctrl+Shift+Espaço.",
                               objectName="suave", wordWrap=True))

        self.intervalo = QSpinBox(minimum=1, maximum=240, suffix=" min", value=int(config.intervalo_minutos))
        form.addRow("Atualizar a cada", self.intervalo)

        self.iniciar = QCheckBox("Iniciar com o Windows", checked=config.iniciar_com_windows)
        if not instalado:
            self.iniciar.setEnabled(False)
            self.iniciar.setToolTip("Disponível na versão instalada (.exe).")
        form.addRow("", self.iniciar)

        diagnostico = QLabel(
            f"Abrir a janela: {_resumo(medicoes.get('abertura'))}<br>"
            f"Busca por tecla: {_resumo(medicoes.get('busca'))}; até aparecer: {_resumo(medicoes.get('busca_tela'))}<br>"
            f"Sincronização: {_resumo(medicoes.get('sincronizacao'))}<br>"
            f"Dados e registro (app.log): {PASTA_DADOS}<br>Versão {VERSAO}",
            objectName="suave", textInteractionFlags=Qt.TextSelectableByMouse)
        form.addRow("Diagnóstico", diagnostico)

        self.erro = QLabel(objectName="suave", wordWrap=True)
        botoes = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        botoes.button(QDialogButtonBox.Save).setText("Salvar")
        botoes.button(QDialogButtonBox.Cancel).setText("Cancelar")
        botoes.accepted.connect(self._salvar)
        botoes.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.erro)
        layout.addWidget(botoes)
        self._resultado_teste.connect(self._mostrar_teste)
        self._avisar_http()

    def _avisar_http(self):
        url = self.servidor.text().strip()
        self.aviso_http.setText("Conexão sem criptografia (http): o token e os dados trafegam abertos na rede. "
                                "Prefira https no servidor." if url.startswith("http://") else "")
        self.aviso_http.setVisible(bool(self.aviso_http.text()))

    def valores(self):
        return {"servidor": self.servidor.text().strip().rstrip("/"),
                "token": self.token.text().strip(),
                "atalho": self.atalho.keySequence().toString(QKeySequence.PortableText),
                "intervalo_minutos": self.intervalo.value(),
                "iniciar_com_windows": self.iniciar.isChecked()}

    def _salvar(self):
        v = self.valores()
        try:
            windows.interpretar_atalho(v["atalho"])
        except ValueError as e:
            self.erro.setText(f"Atalho inválido: {e}")
            return
        if not v["servidor"].startswith(("http://", "https://")):
            self.erro.setText("Informe o endereço do servidor começando com http:// ou https://.")
            return
        self.accept()

    def _testar(self):
        v = self.valores()
        token = v["token"] or ler_token(v["servidor"])
        self.teste.setText("Testando…")

        def testar():
            try:
                r = Cliente(v["servidor"], token, timeout=8).get("eu/")
                self._resultado_teste.emit(f"Conectado como {r.dados['usuario']} ({r.ms:.0f} ms).", True)
            except ErroApi as e:
                self._resultado_teste.emit(str(e), False)

        threading.Thread(target=testar, daemon=True).start()

    def _mostrar_teste(self, texto, ok):
        self.teste.setText(("✔ " if ok else "✖ ") + texto)
