"""Lista única usada nos resultados e no detalhe: cabeçalhos, itens navegáveis e campos copiáveis.

Desenhada à mão (delegate) para ficar rápida com centenas de linhas.
"""
from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from . import tema

ALTURAS = {"cabecalho": 28, "campo": 30, "aviso": 30}


@dataclass(slots=True)
class Linha:
    tipo: str  # cabecalho, item, campo, info, aviso
    titulo: str = ""
    subtitulo: str = ""
    direita: str = ""
    destaque_titulo: list = field(default_factory=list)
    destaque_sub: list = field(default_factory=list)
    destino: tuple | None = None  # ("pessoa", 12)
    copiar: str | None = None
    ponto: str | None = None  # on, off, ? (máquinas)
    apagado: bool = False  # registro inativo
    cor: str | None = None  # chave de tema.cores para o subtítulo (status)

    @property
    def navegavel(self):
        return bool(self.destino or self.copiar)


class Modelo(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.linhas = []

    def definir(self, linhas):
        self.beginResetModel()
        self.linhas = linhas
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.linhas)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        linha = self.linhas[index.row()]
        if role == Qt.UserRole:
            return linha
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return f"{linha.titulo} {linha.subtitulo}".strip()
        return None

    def flags(self, index):
        if index.isValid() and self.linhas[index.row()].navegavel:
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return Qt.NoItemFlags

    def proxima(self, atual, passo):
        """Próxima linha navegável a partir de atual (passo +1/-1), ou atual se não houver."""
        i = atual + passo
        while 0 <= i < len(self.linhas):
            if self.linhas[i].navegavel:
                return i
            i += passo
        return atual

    def primeira(self):
        return next((i for i, l in enumerate(self.linhas) if l.navegavel), -1)


def _desenhar(p, x, y_base, largura, texto, trechos, fonte, fonte_forte, cor, cor_forte):
    """Texto com trechos destacados, cortado com reticências se não couber. Retorna a largura usada."""
    if not texto or largura <= 0:
        return 0
    partes, pos = [], 0
    for ini, fim in trechos:
        if ini > pos:
            partes.append((texto[pos:ini], False))
        partes.append((texto[ini:fim], True))
        pos = fim
    if pos < len(texto):
        partes.append((texto[pos:], False))
    usado = 0
    for trecho, forte in partes:
        f = fonte_forte if forte else fonte
        fm = QFontMetrics(f)
        w = fm.horizontalAdvance(trecho)
        p.setFont(f)
        p.setPen(cor_forte if forte else cor)
        if usado + w > largura:
            p.drawText(x + usado, y_base, fm.elidedText(trecho, Qt.ElideRight, largura - usado))
            return largura
        p.drawText(x + usado, y_base, trecho)
        usado += w
    return usado


class Delegado(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.fonte = QFont("Segoe UI", 10)
        self.fonte_titulo = QFont("Segoe UI", 10)
        self.fonte_titulo.setWeight(QFont.DemiBold)
        self.fonte_forte = QFont("Segoe UI", 10)
        self.fonte_forte.setWeight(QFont.Bold)
        self.fonte_pequena = QFont("Segoe UI", 9)
        self.fonte_pequena_forte = QFont("Segoe UI", 9)
        self.fonte_pequena_forte.setWeight(QFont.Bold)
        self.fonte_cabecalho = QFont("Segoe UI", 8)
        self.fonte_cabecalho.setWeight(QFont.DemiBold)
        self.fonte_cabecalho.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)

    def sizeHint(self, option, index):
        linha = index.data(Qt.UserRole)
        altura = ALTURAS.get(linha.tipo) or (48 if linha.subtitulo else 34)
        return QSize(option.rect.width(), altura)

    def paint(self, p, option, index):
        linha = index.data(Qt.UserRole)
        c = tema.cores
        r = option.rect
        p.save()
        p.setRenderHint(p.RenderHint.Antialiasing)
        selecionada = bool(option.state & QStyle.State_Selected)
        if linha.navegavel and (selecionada or option.state & QStyle.State_MouseOver):
            p.setPen(Qt.NoPen)
            p.setBrush(c["selecao"] if selecionada else c["passar"])
            p.drawRoundedRect(r.adjusted(6, 1, -6, -1), 7, 7)
        x, largura = r.x() + 18, r.width() - 36
        if linha.tipo == "cabecalho":
            p.setFont(self.fonte_cabecalho)
            p.setPen(c["suave"])
            p.drawText(QRect(x, r.y() + 8, largura, 18), Qt.AlignLeft | Qt.AlignVCenter, linha.titulo.upper())
            if linha.direita:
                p.drawText(QRect(x, r.y() + 8, largura, 18), Qt.AlignRight | Qt.AlignVCenter, linha.direita)
        elif linha.tipo == "campo":
            meio = r.y() + r.height() // 2 + 5
            _desenhar(p, x, meio, 160, linha.titulo, [], self.fonte_pequena, self.fonte_pequena, c["suave"],
                      c["suave"])
            dica = "Enter copia" if selecionada else ("copiar" if option.state & QStyle.State_MouseOver else "")
            reserva = 90 if linha.copiar else 0
            _desenhar(p, x + 170, meio, largura - 170 - reserva, linha.subtitulo, linha.destaque_sub, self.fonte,
                      self.fonte_forte, c[linha.cor] if linha.cor else c["texto"], c["cor"])
            if dica and linha.copiar:
                p.setFont(self.fonte_pequena)
                p.setPen(c["suave"])
                p.drawText(QRect(x, r.y(), largura, r.height()), Qt.AlignRight | Qt.AlignVCenter, dica)
        elif linha.tipo == "aviso":
            p.setFont(self.fonte_pequena)
            p.setPen(c[linha.cor or "aviso"])
            p.drawText(QRect(x, r.y(), largura, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(self.fonte_pequena).elidedText(linha.titulo, Qt.ElideRight, largura))
        else:  # item ou info
            recuo = 0
            if linha.ponto:
                cor_ponto = {"on": c["ok"], "off": c["ruim"]}.get(linha.ponto, c["borda"])
                p.setPen(Qt.NoPen)
                p.setBrush(cor_ponto)
                topo = r.y() + (16 if linha.subtitulo else r.height() // 2 - 4)
                p.drawEllipse(x, topo, 8, 8)
                recuo = 16
            largura_direita = 0
            if linha.direita:
                largura_direita = min(QFontMetrics(self.fonte_pequena).horizontalAdvance(linha.direita) + 4,
                                      int(largura * 0.38))
            y1 = r.y() + (22 if linha.subtitulo else r.height() // 2 + 5)
            cor_titulo = c["suave"] if linha.apagado or linha.tipo == "info" else c["texto"]
            fonte_titulo = self.fonte if linha.tipo == "info" else self.fonte_titulo
            _desenhar(p, x + recuo, y1, largura - recuo - largura_direita - 12, linha.titulo, linha.destaque_titulo,
                      fonte_titulo, self.fonte_forte, cor_titulo, c["cor"])
            if linha.subtitulo:
                _desenhar(p, x + recuo, r.y() + 40, largura - recuo, linha.subtitulo, linha.destaque_sub,
                          self.fonte_pequena, self.fonte_pequena_forte, c[linha.cor] if linha.cor else c["suave"],
                          c["cor"])
            if linha.direita:
                p.setFont(self.fonte_pequena)
                p.setPen(c["suave"])
                texto = QFontMetrics(self.fonte_pequena).elidedText(linha.direita, Qt.ElideRight, largura_direita)
                p.drawText(QRect(x, r.y() + (8 if linha.subtitulo else 0), largura,
                                 22 if linha.subtitulo else r.height()), Qt.AlignRight | Qt.AlignVCenter, texto)
        p.restore()
