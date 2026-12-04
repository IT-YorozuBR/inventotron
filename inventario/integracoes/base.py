"""Contrato para fontes externas de dados de dispositivos (ex.: Microsoft Graph/Intune).

Nenhuma integração está implementada. Para criar uma: herde FonteDispositivos, devolva
DispositivoExterno e grave em models.DadosExternos (um registro por equipamento e fonte),
casando pelo número de série e, na falta dele, pelo nome da máquina.
"""
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class DispositivoExterno:
    id_externo: str
    nome: str
    numero_serie: str = ""
    ultimo_checkin: datetime | None = None
    usuario_logado: str = ""
    bruto: dict = field(default_factory=dict)


class FonteDispositivos(ABC):
    nome: str

    @abstractmethod
    def listar(self) -> Iterable[DispositivoExterno]:
        ...
