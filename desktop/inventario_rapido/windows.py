"""Chamadas à API do Windows: atalho global, início com o Windows, foco, cantos arredondados, instância única."""
import ctypes
import sys
import winreg
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
_MODIFICADORES = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "meta": MOD_WIN, "win": MOD_WIN}
_TECLAS = {"space": 0x20, "espaço": 0x20, "home": 0x24, "end": 0x23, "ins": 0x2D, "insert": 0x2D,
           "pause": 0x13, ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF, "`": 0xC0,
           "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE}


def interpretar_atalho(texto):
    """'Ctrl+Alt+I' → (modificadores, tecla virtual). ValueError se não for um atalho válido."""
    partes = [p.strip() for p in texto.replace(" ", "").split("+") if p.strip()]
    if not partes:
        raise ValueError("Atalho vazio.")
    *mods, tecla = partes
    modificadores = 0
    for m in mods:
        if m.lower() not in _MODIFICADORES:
            raise ValueError(f"Modificador desconhecido: {m}")
        modificadores |= _MODIFICADORES[m.lower()]
    if not modificadores:
        raise ValueError("Use ao menos um modificador (Ctrl, Alt, Shift ou Win).")
    t = tecla.lower()
    if len(tecla) == 1 and tecla.isascii() and tecla.isalnum():
        vk = ord(tecla.upper())
    elif t.startswith("f") and t[1:].isdigit() and 1 <= int(t[1:]) <= 24:
        vk = 0x6F + int(t[1:])
    elif t in _TECLAS:
        vk = _TECLAS[t]
    elif len(tecla) == 1 and (codigo := user32.VkKeyScanW(tecla)) != -1:
        vk = codigo & 0xFF  # tecla do layout atual (ex.: Ç no ABNT2)
    else:
        raise ValueError(f"Tecla não suportada no atalho: {tecla}")
    return modificadores, vk


def registrar_atalho(hwnd, ident, texto):
    """True se registrou; False se outro programa já usa o atalho."""
    modificadores, vk = interpretar_atalho(texto)
    user32.UnregisterHotKey(hwnd, ident)
    return bool(user32.RegisterHotKey(hwnd, ident, modificadores | MOD_NOREPEAT, vk))


def mensagem_atalho(endereco, ident):
    msg = wintypes.MSG.from_address(int(endereco))
    return msg.message == WM_HOTKEY and msg.wParam == ident


def trazer_para_frente(hwnd):
    if user32.GetForegroundWindow() != hwnd:
        user32.SetForegroundWindow(hwnd)


def cantos_arredondados(hwnd):
    """Windows 11: cantos arredondados nativos (sem janela translúcida, que é mais lenta)."""
    try:
        preferencia = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(preferencia),
                                                   ctypes.sizeof(preferencia))
    except Exception:
        pass


_mutex = None


def primeira_instancia(nome):
    global _mutex
    _mutex = kernel32.CreateMutexW(None, False, nome)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


# ----- iniciar com o Windows -----

_CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALOR_RUN = "InventarioRapido"


def comando_de_inicio():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --bandeja'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    raiz = Path(__file__).resolve().parent.parent
    return f'"{pythonw}" "{raiz / "executar.pyw"}" --bandeja'


def definir_inicio_automatico(ligado):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CHAVE_RUN, 0, winreg.KEY_SET_VALUE) as chave:
        if ligado:
            winreg.SetValueEx(chave, _VALOR_RUN, 0, winreg.REG_SZ, comando_de_inicio())
        else:
            try:
                winreg.DeleteValue(chave, _VALOR_RUN)
            except FileNotFoundError:
                pass


def inicio_automatico_ligado():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CHAVE_RUN) as chave:
            return bool(winreg.QueryValueEx(chave, _VALOR_RUN)[0])
    except FileNotFoundError:
        return False
