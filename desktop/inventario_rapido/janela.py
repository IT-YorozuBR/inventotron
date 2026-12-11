"""Janela de busca: criada uma vez, depois só escondida e mostrada."""
import json
import logging
import time
from collections import defaultdict, deque

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QToolButton,
                               QVBoxLayout, QWidget)

from . import tema, telas, windows
from .config import PASTA_DADOS
from .dados import termos_da_consulta
from .lista import Delegado, Linha, Modelo

log = logging.getLogger(__name__)
ID_ATALHO = 1
LARGURA, ALTURA = 780, 560
MAX_RECENTES = 8
ARQUIVO_RECENTES = PASTA_DADOS / "recentes.json"


class Janela(QWidget):
    pedir_configuracoes = Signal()

    def __init__(self, sincronizador, config):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.sinc = sincronizador
        self.config = config
        self.indice = None
        self.pilha = [{"tipo": "busca", "texto": ""}]
        self.detalhes = {}  # (tipo, id) → dados do servidor
        self.erros_detalhe = {}
        self.medicoes = defaultdict(lambda: deque(maxlen=200))
        self._inicio_abertura = None
        self._inicio_busca = None
        self._ignorar_texto = False
        self._texto_estado = "Carregando…"
        self._estado_ok = True
        self.recentes = self._ler_recentes()
        self._montar()
        self.hwnd = int(self.winId())  # cria a janela nativa agora (recebe o atalho mesmo escondida)
        windows.cantos_arredondados(self.hwnd)

        sincronizador.indice_pronto.connect(self._novo_indice)
        sincronizador.estado.connect(self._novo_estado)
        sincronizador.detalhe_pronto.connect(self._detalhe_pronto)
        sincronizador.medicao.connect(lambda nome, ms: self.medir(nome, ms))

    # ----- montagem -----

    def _montar(self):
        self.setWindowTitle("Inventário Rápido")
        self.setFixedSize(LARGURA, ALTURA)
        fundo = QFrame(self, objectName="fundo")
        externo = QVBoxLayout(self)
        externo.setContentsMargins(0, 0, 0, 0)
        externo.addWidget(fundo)
        layout = QVBoxLayout(fundo)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(6)

        topo = QHBoxLayout()
        self.botao_voltar = QToolButton(text="←", toolTip="Voltar (Alt+← ou Backspace)")
        self.botao_voltar.clicked.connect(self.voltar)
        self.busca = QLineEdit(objectName="busca")
        self.busca.setPlaceholderText("Buscar pessoa, máquina, matrícula, IP, patrimônio, setor…")
        self.busca.textChanged.connect(self._texto_mudou)
        self.busca.installEventFilter(self)
        self.botao_sinc = QToolButton(text="⟳", toolTip="Atualizar dados agora (Ctrl+R)")
        self.botao_sinc.clicked.connect(self.sinc.sincronizar)
        botao_config = QToolButton(text="⚙", toolTip="Configurações")
        botao_config.clicked.connect(self.pedir_configuracoes)
        for w in (self.botao_voltar, self.busca, self.botao_sinc, botao_config):
            topo.addWidget(w)
        topo.setStretch(1, 1)
        layout.addLayout(topo)

        self.caminho = QLabel(objectName="caminho", textFormat=Qt.RichText)
        self.caminho.linkActivated.connect(lambda i: self._ir_para(int(i)))
        self.caminho.setContentsMargins(8, 0, 8, 0)
        layout.addWidget(self.caminho)

        self.cabecalho = QWidget()
        cab = QHBoxLayout(self.cabecalho)
        cab.setContentsMargins(8, 0, 4, 0)
        self.titulo = QLabel(objectName="titulo", textInteractionFlags=Qt.TextSelectableByMouse)
        cab.addWidget(self.titulo)
        self.selos = QLabel(objectName="selo")
        cab.addWidget(self.selos)
        cab.addStretch(1)
        self.botao_copiar = QToolButton(text="⧉ Copiar", toolTip="Copiar identificação (Ctrl+Shift+C)")
        self.botao_copiar.clicked.connect(self.copiar_principal)
        botao_site = QToolButton(text="↗ Abrir no site", toolTip="Abrir no navegador (Ctrl+O)")
        botao_site.clicked.connect(self.abrir_no_site)
        cab.addWidget(self.botao_copiar)
        cab.addWidget(botao_site)
        layout.addWidget(self.cabecalho)
        layout.addWidget(QFrame(objectName="linha"))

        self.modelo = Modelo()
        self.lista = QListView()
        self.lista.setModel(self.modelo)
        self.lista.setItemDelegate(Delegado(self.lista))
        self.lista.setFocusPolicy(Qt.NoFocus)  # o foco fica sempre no campo de busca
        self.lista.setMouseTracking(True)
        self.lista.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lista.clicked.connect(lambda i: self.ativar(i.row()))
        self.lista.viewport().installEventFilter(self)
        layout.addWidget(self.lista, 1)

        rodape = QHBoxLayout()
        rodape.setContentsMargins(8, 0, 8, 0)
        self.estado = QLabel(objectName="rodape")
        self.dicas = QLabel(objectName="rodape")
        rodape.addWidget(self.estado, 1)
        rodape.addWidget(self.dicas)
        layout.addLayout(rodape)

        for tecla, acao in (("Ctrl+R", self.sinc.sincronizar), ("F5", self.sinc.sincronizar),
                            ("Ctrl+O", self.abrir_no_site), ("Ctrl+Shift+C", self.copiar_principal),
                            ("Alt+Left", self.voltar), ("Ctrl+,", self.pedir_configuracoes)):
            QShortcut(QKeySequence(tecla), self, acao)
        self._renderizar()

    # ----- mostrar e esconder -----

    def aquecer(self):
        """Pinta a janela fora da tela uma vez: a 1ª abertura de verdade não paga fontes e layout."""
        if self.indice and self.indice.pessoas:
            amostra = next(iter(self.indice.pessoas.values()))["nome"][:3]
            termos = termos_da_consulta(amostra)
            self.modelo.definir(telas.linhas_resultados(self.indice, self.indice.buscar(amostra), termos))
        self.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.show()
        self.grab()
        self.hide()
        self.setAttribute(Qt.WA_DontShowOnScreen, False)
        if int(self.winId()) != self.hwnd:
            log.error("a janela nativa foi recriada no aquecimento: o atalho pode ter parado")
        self._renderizar()

    def nativeEvent(self, tipo, mensagem):
        if tipo == b"windows_generic_MSG" and windows.mensagem_atalho(mensagem, ID_ATALHO):
            self.alternar(time.perf_counter())
            return True, 0
        return False, 0

    def registrar_atalho(self, texto):
        return windows.registrar_atalho(self.hwnd, ID_ATALHO, texto)

    def alternar(self, inicio=None):
        if self.isVisible() and self.isActiveWindow():
            self.esconder()
        else:
            self.mostrar(inicio)

    def mostrar(self, inicio=None):
        self._inicio_abertura = inicio or time.perf_counter()
        tela = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = tela.availableGeometry()
        self.move(area.center().x() - LARGURA // 2, area.top() + int(area.height() * 0.16))
        self.show()
        self.raise_()
        self.activateWindow()
        windows.trazer_para_frente(self.hwnd)
        self.busca.setFocus()
        self.busca.selectAll()

    def esconder(self):
        self.hide()

    def changeEvent(self, evento):
        # Clicar fora esconde (menus abertos pela própria janela não contam).
        if evento.type() == QEvent.ActivationChange and self.isVisible() and not self.isActiveWindow():
            QTimer.singleShot(0, self._esconder_se_inativa)
        super().changeEvent(evento)

    def _esconder_se_inativa(self):
        if self.isVisible() and not self.isActiveWindow() and not QApplication.activePopupWidget():
            self.esconder()

    # ----- medições -----

    def medir(self, nome, ms):
        self.medicoes[nome].append(ms)
        log.info("medição %s: %.1f ms", nome, ms)

    def _pintou(self):
        agora = time.perf_counter()
        if self._inicio_abertura is not None:
            self.medir("abertura", (agora - self._inicio_abertura) * 1000)
            self._inicio_abertura = None
        if self._inicio_busca is not None:
            self.medir("busca_tela", (agora - self._inicio_busca) * 1000)
            self._inicio_busca = None

    def eventFilter(self, obj, evento):
        tipo = evento.type()
        if tipo == QEvent.Paint and obj is self.lista.viewport() and (
                self._inicio_abertura is not None or self._inicio_busca is not None):
            QTimer.singleShot(0, self._pintou)  # roda logo depois da pintura
        elif tipo == QEvent.KeyPress and obj is self.busca:
            return self._tecla(evento)
        return super().eventFilter(obj, evento)

    # ----- teclado -----

    def _tecla(self, e):
        tecla, mods = e.key(), e.modifiers()
        if tecla == Qt.Key_Down:
            self._mover(1)
        elif tecla == Qt.Key_Up:
            self._mover(-1)
        elif tecla == Qt.Key_PageDown:
            self._mover(1, 8)
        elif tecla == Qt.Key_PageUp:
            self._mover(-1, 8)
        elif tecla in (Qt.Key_Return, Qt.Key_Enter):
            if mods & Qt.ControlModifier:
                self.abrir_no_site()
            else:
                self.ativar(self._linha_atual())
        elif tecla == Qt.Key_Escape:
            if len(self.pilha) > 1:
                self.voltar()
            else:
                self.esconder()
        elif tecla == Qt.Key_Backspace and not self.busca.text() and len(self.pilha) > 1:
            self.voltar()
        elif tecla == Qt.Key_Left and mods & Qt.AltModifier:
            self.voltar()
        else:
            return False
        return True

    def _linha_atual(self):
        indices = self.lista.selectionModel().selectedIndexes()
        return indices[0].row() if indices else -1

    def _selecionar(self, linha):
        if 0 <= linha < len(self.modelo.linhas):
            indice = self.modelo.index(linha)
            self.lista.selectionModel().setCurrentIndex(indice, QItemSelectionModel.ClearAndSelect)
            self.lista.scrollTo(indice)
        else:
            self.lista.selectionModel().clearSelection()

    def _mover(self, passo, vezes=1):
        atual = self._linha_atual()
        if atual < 0:
            self._selecionar(self.modelo.primeira())
            return
        for _ in range(vezes):
            atual = self.modelo.proxima(atual, passo)
        self._selecionar(atual)
        if passo < 0 and atual == self.modelo.primeira():
            self.lista.scrollToTop()  # mostra o cabeçalho do primeiro grupo

    # ----- ações -----

    def ativar(self, linha):
        if not 0 <= linha < len(self.modelo.linhas):
            return
        item = self.modelo.linhas[linha]
        self._selecionar(linha)
        if item.destino:
            self.abrir(*item.destino)
        elif item.copiar:
            self.copiar(item.copiar)

    def copiar(self, valor):
        QGuiApplication.clipboard().setText(valor)
        self._aviso_rodape(f"Copiado: {valor}")

    def copiar_principal(self):
        estado = self.pilha[-1]
        if estado["tipo"] != "busca" and self.indice and self.indice.existe(estado["tipo"], estado["id"]):
            self.copiar(telas.detalhe(self.indice, estado["tipo"], estado["id"])[3])

    def abrir_no_site(self):
        if not self.config.url:
            return
        estado = self.pilha[-1]
        alvo = (estado["tipo"], estado["id"]) if estado["tipo"] != "busca" else None
        if not alvo and (linha := self._linha_atual()) >= 0:
            alvo = self.modelo.linhas[linha].destino
        if alvo and alvo[0] in telas.CAMINHO_NO_SITE:
            caminho = telas.CAMINHO_NO_SITE[alvo[0]].format(alvo[1])
        else:
            caminho = "/?q=" + QUrl.toPercentEncoding(self.busca.text()).data().decode()
        QDesktopServices.openUrl(QUrl(self.config.url + caminho))
        self.esconder()

    def _aviso_rodape(self, texto):
        self.estado.setText(texto)
        QTimer.singleShot(1800, self._atualizar_rodape)

    # ----- navegação -----

    def abrir(self, tipo, pk):
        if not self.indice or not self.indice.existe(tipo, pk):
            return
        self.pilha[-1]["linha"] = self._linha_atual()
        self.pilha.append({"tipo": tipo, "id": pk})
        del self.pilha[:-30]
        self._lembrar(tipo, pk)
        self._definir_texto("")
        self.sinc.carregar_detalhe(tipo, pk)  # mostra já com o índice; o resto chega do servidor
        self._renderizar()

    def voltar(self):
        if len(self.pilha) > 1:
            self._ir_para(len(self.pilha) - 2)

    def _ir_para(self, posicao):
        del self.pilha[posicao + 1:]
        estado = self.pilha[-1]
        self._definir_texto(estado.get("texto", "") if estado["tipo"] == "busca" else "")
        if estado["tipo"] != "busca":
            self.sinc.carregar_detalhe(estado["tipo"], estado["id"])
        self._renderizar(estado.get("linha"))

    def _definir_texto(self, texto):
        self._ignorar_texto = True
        self.busca.setText(texto)
        self._ignorar_texto = False

    def _texto_mudou(self, texto):
        if self._ignorar_texto:
            return
        if self.pilha[-1]["tipo"] != "busca":
            if not texto:
                return
            self.pilha = [{"tipo": "busca", "texto": texto}]  # digitar num detalhe começa nova busca
        self.pilha[-1]["texto"] = texto
        self._renderizar()

    # ----- desenho -----

    def _renderizar(self, linha=None):
        estado = self.pilha[-1]
        if estado["tipo"] == "busca":
            self._renderizar_busca()
            if isinstance(linha, int) and linha >= 0:
                self._selecionar(linha)
        else:
            self._renderizar_detalhe(estado["tipo"], estado["id"], linha)
        self.botao_voltar.setEnabled(len(self.pilha) > 1)
        self._atualizar_caminho()
        self._atualizar_rodape()

    def _renderizar_busca(self):
        inicio = time.perf_counter()
        texto = self.pilha[-1]["texto"]
        termos = termos_da_consulta(texto)
        self.cabecalho.hide()
        if not self.indice:
            linhas = [Linha("aviso", "Sem dados ainda. " + (self.sinc.ultimo_erro or "Aguardando o servidor…"),
                            cor="suave")]
        elif len(" ".join(termos)) < 2:
            linhas = telas.linhas_recentes(self.indice, self.recentes) or [
                Linha("aviso", "Digite ao menos 2 letras. ↑↓ navegam, Enter abre, Esc fecha.", cor="suave")]
        else:
            grupos = self.indice.buscar(texto)
            linhas = telas.linhas_resultados(self.indice, grupos, termos) or [
                Linha("aviso", f"Nada encontrado para “{texto.strip()}”.", cor="suave")]
        self.modelo.definir(linhas)
        self._selecionar(self.modelo.primeira())
        self.lista.scrollToTop()
        if termos:
            self.medir("busca", (time.perf_counter() - inicio) * 1000)
            self._inicio_busca = inicio

    def _renderizar_detalhe(self, tipo, pk, linha=None):
        if not self.indice or not self.indice.existe(tipo, pk):
            self.cabecalho.hide()
            self.modelo.definir([Linha("aviso", "Este registro não existe mais no servidor.", cor="suave")])
            return
        chave = (tipo, pk)
        titulo, selos, linhas, _ = telas.detalhe(self.indice, tipo, pk, self.detalhes.get(chave),
                                                 self.erros_detalhe.get(chave, ""))
        self.titulo.setText(titulo)
        self.selos.setText(" · ".join(selos))
        self.selos.setVisible(bool(selos))
        self.cabecalho.show()
        rolagem = self.lista.verticalScrollBar().value() if linha == "manter" else 0
        atual = self._linha_atual() if linha == "manter" else linha
        self.modelo.definir(linhas)
        if isinstance(atual, int) and 0 <= atual < len(linhas) and linhas[atual].navegavel:
            self._selecionar(atual)
        else:
            self._selecionar(self.modelo.primeira())
        self.lista.verticalScrollBar().setValue(rolagem)

    def _atualizar_caminho(self):
        if len(self.pilha) <= 1:
            self.caminho.hide()
            return
        partes = []
        for i, e in enumerate(self.pilha):
            if e["tipo"] == "busca":
                rotulo = f"Busca “{e['texto'].strip()}”" if e["texto"].strip() else "Início"
            elif self.indice and self.indice.existe(e["tipo"], e["id"]):
                rotulo = self.indice.titulo(e["tipo"], e["id"])
            else:
                rotulo = "?"
            rotulo = rotulo.replace("&", "&amp;").replace("<", "&lt;")
            partes.append(rotulo if i == len(self.pilha) - 1 else
                          f'<a href="{i}" style="color:{tema.atual["cor"]};text-decoration:none">{rotulo}</a>')
        self.caminho.setText("&nbsp;›&nbsp;".join(partes[-5:]))
        self.caminho.show()

    def _atualizar_rodape(self):
        self.estado.setText(self._texto_estado)
        self.estado.setStyleSheet("" if self._estado_ok else f"color: {tema.atual['aviso']};")
        if self.pilha[-1]["tipo"] == "busca":
            self.dicas.setText("↑↓ navegar · Enter abrir · Ctrl+O site · Esc fechar")
        else:
            self.dicas.setText("Enter abrir/copiar · Backspace voltar · Ctrl+O site")

    # ----- dados chegando -----

    def _novo_indice(self, indice):
        primeira = self.indice is None
        self.indice = indice
        if primeira and not self.isVisible():
            self.aquecer()
            return
        self._renderizar("manter" if self.pilha[-1]["tipo"] != "busca" else None)

    def _novo_estado(self, texto, ok):
        self._texto_estado, self._estado_ok = texto, ok
        if self.indice:
            self._texto_estado += " · " + self.indice.resumo()
        self._atualizar_rodape()
        if self.pilha[-1]["tipo"] == "busca" and not self.indice:
            self._renderizar()

    def _detalhe_pronto(self, tipo, pk, dados, erro):
        chave = (tipo, pk)
        if dados is not None:
            self.detalhes[chave] = dados
            self.erros_detalhe.pop(chave, None)
        else:
            self.erros_detalhe[chave] = erro
        estado = self.pilha[-1]
        if estado["tipo"] == tipo and estado.get("id") == pk:
            self._renderizar_detalhe(tipo, pk, "manter")

    # ----- recentes -----

    def _ler_recentes(self):
        try:
            return [tuple(r) for r in json.loads(ARQUIVO_RECENTES.read_text(encoding="utf-8"))][:MAX_RECENTES]
        except (OSError, ValueError):
            return []

    def _lembrar(self, tipo, pk):
        self.recentes = [(tipo, pk)] + [r for r in self.recentes if r != (tipo, pk)][:MAX_RECENTES - 1]
        try:
            PASTA_DADOS.mkdir(parents=True, exist_ok=True)
            ARQUIVO_RECENTES.write_text(json.dumps(self.recentes), encoding="utf-8")
        except OSError:
            pass
