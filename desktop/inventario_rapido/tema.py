"""Cores do site (inventario/static/css/app.css), claro e escuro, seguindo o tema do Windows."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette

CLARO = {"fundo": "#ffffff", "campo": "#f6f7f9", "texto": "#1c2430", "suave": "#667085", "borda": "#dde1e8",
         "cor": "#1d5fd1", "selecao": "#e8effc", "passar": "#f2f4f7", "ok": "#14804a", "ruim": "#c0352b",
         "aviso": "#8a5a00"}
ESCURO = {"fundo": "#1a1f28", "campo": "#12151b", "texto": "#e6e9ef", "suave": "#98a2b3", "borda": "#2c333f",
          "cor": "#7aa8ff", "selecao": "#243150", "passar": "#212734", "ok": "#4cc38a", "ruim": "#ff7b72",
          "aviso": "#f0b849"}

atual = dict(CLARO)
cores = {}


def escuro():
    forcado = os.environ.get("INVENTARIO_RAPIDO_TEMA")  # claro/escuro, para testes
    if forcado in ("claro", "escuro"):
        return forcado == "escuro"
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def aplicar(app):
    atual.clear()
    atual.update(ESCURO if escuro() else CLARO)
    cores.clear()
    cores.update({k: QColor(v) for k, v in atual.items()})
    paleta = QPalette()
    for papel, chave in ((QPalette.Window, "fundo"), (QPalette.Base, "campo"), (QPalette.Text, "texto"),
                         (QPalette.WindowText, "texto"), (QPalette.ButtonText, "texto"), (QPalette.Button, "campo"),
                         (QPalette.Highlight, "cor"), (QPalette.PlaceholderText, "suave"),
                         (QPalette.ToolTipBase, "fundo"), (QPalette.ToolTipText, "texto"), (QPalette.Link, "cor")):
        paleta.setColor(papel, cores[chave])
    paleta.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    app.setPalette(paleta)
    app.setStyleSheet(QSS.format(**atual))


QSS = """
#fundo {{ background: {fundo}; border: 1px solid {borda}; }}
QLineEdit#busca {{ background: transparent; border: none; color: {texto}; font-size: 17px; padding: 4px 2px;
                   selection-background-color: {cor}; }}
QListView {{ background: transparent; border: none; outline: 0; }}
QLabel {{ color: {texto}; }}
QLabel#suave, QLabel#rodape, QLabel#caminho {{ color: {suave}; }}
QLabel#titulo {{ font-size: 18px; font-weight: 600; }}
QLabel#selo {{ color: {aviso}; border: 1px solid {aviso}; border-radius: 6px; padding: 0 6px; font-size: 11px; }}
QFrame#linha {{ background: {borda}; max-height: 1px; min-height: 1px; border: none; }}
QToolButton {{ border: none; border-radius: 6px; padding: 4px 8px; color: {suave}; }}
QToolButton:hover {{ background: {passar}; color: {texto}; }}
QToolButton:disabled {{ color: {borda}; }}
QPushButton {{ border: 1px solid {borda}; border-radius: 6px; padding: 5px 12px; background: {campo}; color: {texto}; }}
QPushButton:hover {{ border-color: {cor}; }}
QPushButton:default {{ background: {cor}; color: #ffffff; border-color: {cor}; }}
QDialog {{ background: {fundo}; }}
QDialog QLineEdit, QDialog QSpinBox, QKeySequenceEdit QLineEdit {{ background: {campo}; border: 1px solid {borda};
    border-radius: 6px; padding: 5px; color: {texto}; }}
QCheckBox {{ color: {texto}; }}
QMenu {{ background: {fundo}; color: {texto}; border: 1px solid {borda}; }}
QMenu::item:selected {{ background: {selecao}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {borda}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
"""
