"""Normalização dos valores vindos das planilhas."""
import ipaddress
import re
import unicodedata
from datetime import date, datetime

from django.conf import settings

PARTICULAS = {"de", "da", "do", "dos", "das", "e"}
SIGLAS = {"ti", "rh", "adm"}
LOGIN = re.compile(r"[a-z0-9_]+(\.[a-z0-9_]+)*")


def texto(valor):
    """Texto sem espaços sobrando (inclui espaço não separável). Vazio vira ''."""
    if valor is None:
        return ""
    if isinstance(valor, float):
        if valor != valor:  # NaN
            return ""
        if valor.is_integer():
            valor = int(valor)
    s = " ".join(str(valor).replace("\xa0", " ").split())
    return "" if s.lower() in {"nan", "nat", "-"} else s


def sem_acento(s):
    s = unicodedata.normalize("NFKD", texto(s))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def nome_proprio(s, siglas=()):
    partes = []
    for i, p in enumerate(texto(s).lower().split()):
        if p in siglas:
            partes.append(p.upper())
        elif i and p in PARTICULAS:
            partes.append(p)
        else:
            partes.append("-".join(x[:1].upper() + x[1:] for x in p.split("-")))
    return " ".join(partes)


def nome_setor(s):
    return nome_proprio(s, SIGLAS)


def matricula(valor):
    """YAB001134 -> YAB01134; 'eta  19' -> 'ETA 19'."""
    s = texto(valor).upper()
    m = re.fullmatch(r"YAB\s*(\d+)", s)
    return "YAB" + str(int(m[1])).zfill(5) if m else s


def mac(valor):
    """Retorna (mac_normalizado, valido)."""
    s = texto(valor)
    if not s:
        return "", True
    h = re.sub(r"[\s:.\-]", "", s).upper()
    if not re.fullmatch(r"[0-9A-F]{12}", h):
        return "", False
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)), True


def memoria_gb(valor):
    s = texto(valor)
    if not s:
        return None, True
    m = re.fullmatch(r"(\d{1,5})\s*(gb|g)?", s.lower())
    return (int(m[1]), True) if m else (None, False)


def ip(valor):
    s = texto(valor)
    if not s:
        return None, True
    try:
        end = ipaddress.ip_address(s)
    except ValueError:
        return None, False
    if end.is_unspecified or end.is_multicast or end.is_loopback:
        return None, False
    return str(end), True


def data_hora(valor):
    """Aceita datetime/date do Excel ou texto. Retorna (datetime|None, valido)."""
    if isinstance(valor, date):
        if valor != valor:  # NaT
            return None, True
        return datetime(valor.year, valor.month, valor.day, getattr(valor, "hour", 0),
                        getattr(valor, "minute", 0), getattr(valor, "second", 0)), True
    s = texto(valor)
    if not s:
        return None, True
    for formato in ("%d/%m/%Y", "%d/%m/%Y %H:%M", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, formato), True
        except ValueError:
            pass
    return None, False


def email(valor):
    """Retorna (email, login, problema).

    Domínios antigos (@YAB, @yab.com.br...) viram EMAIL_DOMINIO e 'nome.sobrenome' sem
    domínio é completado. Contas locais (ex.: Administrador@IN0112) não são e-mails.
    """
    s = texto(valor).lower()
    if not s:
        return "", "", ""
    if "@" in s:
        usuario, _, dominio = s.partition("@")
        if not LOGIN.fullmatch(sem_acento(usuario)):
            return "", "", f"e-mail inválido: {texto(valor)}"
        if dominio in settings.EMAIL_DOMINIOS_ANTIGOS:
            return f"{usuario}@{settings.EMAIL_DOMINIO}", usuario, ""
        if "." in dominio:
            return s, usuario, ""
        return "", "", f"conta sem domínio de e-mail reconhecido: {texto(valor)}"
    if "." in s and LOGIN.fullmatch(s):
        return f"{s}@{settings.EMAIL_DOMINIO}", s, ""
    return "", "", f"e-mail inválido: {texto(valor)}"
