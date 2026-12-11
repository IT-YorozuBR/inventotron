"""Mede o app de verdade: inicia, dispara o atalho global, digita, navega e lê os tempos do app.log.

Uso (numa sessão com tela, o app aparece durante o teste):
    set INVENTARIO_RAPIDO_TOKEN=itk_...
    python ferramentas\\medir.py --servidor http://127.0.0.1:8085 [--exe dist\\InventarioRapido\\InventarioRapido.exe]

Usa uma pasta de configuração temporária: não mexe na configuração nem no cache do usuário.
"""
import argparse
import ctypes
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32")
psapi = ctypes.WinDLL("psapi")
kernel32 = ctypes.WinDLL("kernel32")
VK_CONTROL, VK_MENU, VK_RETURN, VK_ESCAPE, VK_BACK, VK_DOWN = 0x11, 0x12, 0x0D, 0x1B, 0x08, 0x28
KEYUP = 0x2
RAIZ = Path(__file__).resolve().parent.parent


def tecla(vk, *mods):
    for m in mods:
        user32.keybd_event(m, 0, 0, 0)
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, KEYUP, 0)
    for m in reversed(mods):
        user32.keybd_event(m, 0, KEYUP, 0)


def atalho():
    tecla(ord("I"), VK_CONTROL, VK_MENU)


def digitar(texto, intervalo=0.12):
    for c in texto:
        vk = user32.VkKeyScanW(ord(c)) & 0xFF
        tecla(vk)
        time.sleep(intervalo)


class MEMORIA(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
        (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                       "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                       "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                                       "PrivateUsage")]


def memoria_mb(pid):
    h = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
    m = MEMORIA()
    m.cb = ctypes.sizeof(m)
    psapi.GetProcessMemoryInfo(h, ctypes.byref(m), m.cb)
    kernel32.CloseHandle(h)
    return m.WorkingSetSize / 2**20, m.PrivateUsage / 2**20


def capturar(arquivo):
    """Captura a janela do app (precisa estar visível)."""
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QGuiApplication

    # A aplicação Qt torna o processo ciente de DPI: depois dela, GetWindowRect dá pixels reais.
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    hwnd = user32.FindWindowW(None, "Inventário Rápido")
    if not hwnd or not user32.IsWindowVisible(hwnd):
        print(f"captura {arquivo.name} ignorada: a janela do app não está visível")
        return  # nunca captura a tela inteira
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    tela = QGuiApplication.primaryScreen().grabWindow(0)
    tela.copy(QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)).save(str(arquivo))


def esperar_log(log, padrao, depois=0, limite=30):
    fim = time.time() + limite
    while time.time() < fim:
        if log.exists():
            linhas = log.read_text(encoding="utf-8").splitlines()[depois:]
            for linha in linhas:
                if re.search(padrao, linha):
                    return linha
        time.sleep(0.1)
    raise TimeoutError(padrao)


def medicoes(log):
    valores = {}
    for linha in log.read_text(encoding="utf-8").splitlines():
        if m := re.search(r"medição (\w+): ([\d.]+) ms", linha):
            valores.setdefault(m[1], []).append(float(m[2]))
    return valores


def resumo(v):
    v = sorted(v)
    p95 = v[min(len(v) - 1, int(len(v) * 0.95))]
    return f"mediana {statistics.median(v):6.1f} ms · p95 {p95:6.1f} ms · máx {v[-1]:6.1f} ms (n={len(v)})"


def iniciar(args, pasta):
    env = dict(os.environ, INVENTARIO_RAPIDO_PASTA=str(pasta))
    comando = [args.exe] if args.exe else [str(Path(sys.executable).with_name("pythonw.exe")),
                                            str(RAIZ / "executar.pyw")]
    inicio = time.perf_counter()
    processo = subprocess.Popen(comando + ["--bandeja"], env=env, cwd=RAIZ)
    return processo, inicio


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--servidor", required=True)
    p.add_argument("--exe")
    p.add_argument("--capturas", default=str(Path(tempfile.gettempdir()) / "inventario-rapido-capturas"))
    p.add_argument("--busca", default="joao silva")
    p.add_argument("--maquina", default="")
    args = p.parse_args()
    if not os.environ.get("INVENTARIO_RAPIDO_TOKEN"):
        sys.exit("Defina INVENTARIO_RAPIDO_TOKEN.")
    pasta = Path(tempfile.mkdtemp(prefix="inventario-rapido-medir-"))
    capturas = Path(args.capturas)
    capturas.mkdir(parents=True, exist_ok=True)
    (pasta / "config.json").write_text(json.dumps({"servidor": args.servidor}), encoding="utf-8")
    log = pasta / "app.log"
    relatorio = {}

    # 1ª execução: sem cache (sincronização completa)
    processo, inicio = iniciar(args, pasta)
    try:
        esperar_log(log, r"iniciada em")
        relatorio["inicio_ate_pronto_s"] = time.perf_counter() - inicio
        esperar_log(log, r"sincronização \d+ ms")
        relatorio["sincronizacao_completa"] = esperar_log(log, r"sincronização \d+ ms").split(": ", 1)[1]
        time.sleep(1)
        relatorio["memoria_mb (working set, privada)"] = "%.0f / %.0f" % memoria_mb(processo.pid)

        for i in range(20):  # abrir/fechar pelo atalho global
            atalho()
            time.sleep(0.35)
            if i == 0:
                capturar(capturas / "1-vazia.png")
            atalho()
            time.sleep(0.25)

        atalho()
        time.sleep(0.4)
        digitar(args.busca)
        time.sleep(0.5)
        capturar(capturas / "2-busca.png")
        tecla(VK_RETURN)
        time.sleep(1.0)
        capturar(capturas / "3-detalhe.png")
        if args.maquina:
            digitar(args.maquina, 0.05)
            time.sleep(0.3)
            tecla(VK_RETURN)
            time.sleep(1.0)
            capturar(capturas / "4-maquina.png")
            for _ in range(30):  # desce até o primeiro usuário e abre
                tecla(VK_DOWN)
            time.sleep(0.2)
            capturar(capturas / "5-maquina-rolada.png")
        tecla(VK_BACK)
        time.sleep(0.4)
        capturar(capturas / "6-voltou.png")
        tecla(VK_ESCAPE)
        tecla(VK_ESCAPE)
        time.sleep(0.3)
        atalho()
        time.sleep(0.3)
        tecla(VK_BACK)
        digitar("jaoo", 0.12)
        time.sleep(0.4)
        capturar(capturas / "7-aproximada.png")
        n = len(log.read_text(encoding="utf-8").splitlines())
        tecla(ord("R"), VK_CONTROL)  # sincronização forçada (deve dar 304)
        relatorio["sincronizacao_sem_mudanca"] = esperar_log(log, r"sincronização \d+ ms", n).split(": ", 1)[1]
        tecla(VK_ESCAPE)
        relatorio["memoria_mb_depois_de_usar"] = "%.0f / %.0f" % memoria_mb(processo.pid)
    finally:
        processo.kill()
        processo.wait()
    m1 = medicoes(log)

    # 2ª execução: com cache em disco
    log.rename(pasta / "app-1.log")
    processo, inicio = iniciar(args, pasta)
    try:
        linha = esperar_log(log, r"medição cache")
        relatorio["carregar_cache_ms"] = linha.rsplit(": ", 1)[1]
        relatorio["sincronizacao_com_cache"] = esperar_log(log, r"sincronização \d+ ms").split(": ", 1)[1]
    finally:
        processo.kill()
        processo.wait()

    for nome in ("abertura", "busca", "busca_tela", "montar_indice"):
        if nome in m1:
            relatorio[nome] = resumo(m1[nome])
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))
    print("capturas em", capturas)


if __name__ == "__main__":
    main()
