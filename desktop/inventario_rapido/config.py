"""Configuração do usuário (%APPDATA%) e token (Gerenciador de Credenciais do Windows)."""
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

log = logging.getLogger(__name__)

APP = "InventarioRapido"
# INVENTARIO_RAPIDO_PASTA isola configuração e cache (usado nas medições e testes).
_BASE = os.environ.get("INVENTARIO_RAPIDO_PASTA")
PASTA_CONFIG = Path(_BASE or os.environ.get("APPDATA") or Path.home()) / ("" if _BASE else APP)
PASTA_DADOS = Path(_BASE or os.environ.get("LOCALAPPDATA") or Path.home()) / ("" if _BASE else APP)
ARQUIVO = PASTA_CONFIG / "config.json"


def pasta_do_programa():
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


@dataclass
class Config:
    servidor: str = ""
    atalho: str = "Ctrl+Alt+I"
    intervalo_minutos: int = 5
    iniciar_com_windows: bool = True

    @property
    def url(self):
        return self.servidor.strip().rstrip("/")

    @classmethod
    def carregar(cls):
        """Padrões < config.padrao.json ao lado do programa (instalação em massa) < config do usuário."""
        valores = {}
        for arquivo in (pasta_do_programa() / "config.padrao.json", ARQUIVO):
            try:
                valores.update(json.loads(arquivo.read_text(encoding="utf-8")))
            except FileNotFoundError:
                pass
            except (OSError, ValueError) as e:
                log.warning("configuração ignorada (%s): %s", arquivo, e)
        nomes = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in valores.items() if k in nomes})

    def salvar(self):
        PASTA_CONFIG.mkdir(parents=True, exist_ok=True)
        temporario = ARQUIVO.with_suffix(".tmp")
        temporario.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        temporario.replace(ARQUIVO)


def ler_token(servidor):
    if token := os.environ.get("INVENTARIO_RAPIDO_TOKEN"):
        return token
    try:
        import keyring

        return keyring.get_password(APP, servidor) or ""
    except Exception as e:  # cofre indisponível
        log.warning("não foi possível ler o token: %s", e)
        return ""


def gravar_token(servidor, token):
    import keyring

    if token:
        keyring.set_password(APP, servidor, token)
    else:
        try:
            keyring.delete_password(APP, servidor)
        except Exception:
            pass
