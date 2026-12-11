# PyInstaller: pyinstaller InventarioRapido.spec  →  dist\InventarioRapido\InventarioRapido.exe
# Modo pasta (onedir): abre mais rápido que o arquivo único, que se descompacta a cada início.

a = Analysis(
    ["executar.pyw"],
    pathex=["."],
    datas=[("inventario_rapido/recursos/icone.ico", "recursos")],
    hiddenimports=["keyring.backends.Windows"],
    excludes=["tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtSvg",
              "PySide6.QtOpenGL", "PySide6.QtPdf", "PySide6.QtDBus"],
    noarchive=False,
)

# Fora do pacote o que o app não usa: OpenGL por software, SVG, OpenSSL do Qt (o HTTPS é feito pelo
# Python), plugins sobrando e traduções de outros idiomas. Reduz o tamanho e o tempo de abertura.
def _manter(item):
    destino = item[0].replace("\\", "/").lower()
    if destino.endswith(("libcrypto-3-x64.dll", "libssl-3-x64.dll")):
        return False  # OpenSSL que acompanha o Qt; o do Python (libssl-3.dll) fica
    if "pyside6/" not in destino:
        return True
    if destino.endswith(("opengl32sw.dll", "qt6svg.dll")):
        return False
    if "/plugins/" in destino:
        return destino.endswith(("platforms/qwindows.dll", "imageformats/qico.dll"))
    if "/translations/" in destino:
        return destino.endswith("qtbase_pt_br.qm")
    return True


a.binaries = [b for b in a.binaries if _manter(b)]
a.datas = [d for d in a.datas if _manter(d)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="InventarioRapido",
    icon="inventario_rapido/recursos/icone.ico",
    console=False,
    upx=False,
    version="versao.txt",
)
coll = COLLECT(exe, a.binaries, a.datas, name="InventarioRapido", upx=False)
