"""Verificação online/offline: ping (icmplib), depois portas TCP, e resolução DNS."""
import asyncio
import logging
import re
import socket
from collections import Counter
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from icmplib import async_ping

from .models import Equipamento, EventoStatus, StatusRede

log = logging.getLogger("monitor")
NOME_DNS = re.compile(r"[A-Za-z0-9_-]{1,63}(\.[A-Za-z0-9_-]{1,63})*")


@dataclass
class Alvo:
    pk: int
    ip: str | None
    nome: str  # vazio quando não dá para usar o DNS
    motivo: str = ""


@dataclass
class Resultado:
    pk: int
    online: bool | None  # None = não foi possível verificar
    metodo: str = ""
    ip_resolvido: str | None = None
    ip_divergente: bool = False
    detalhe: str = ""


def montar_alvos(equipamentos):
    repetidos = Counter(n.lower() for n in Equipamento.objects.filter(ativo=True)
                        .values_list("hostname", flat=True))
    alvos = []
    for e in equipamentos:
        nome, motivo = e.hostname, ""
        if not NOME_DNS.fullmatch(nome):
            nome, motivo = "", "nome não é um hostname válido; cadastre o IP"
        elif repetidos[nome.lower()] > 1:
            nome, motivo = "", "nome repetido em várias máquinas; cadastre o IP"
        alvos.append(Alvo(e.pk, e.ip, nome, motivo))
    return alvos


async def resolver(nome):
    loop = asyncio.get_running_loop()
    nomes = [nome]
    if settings.DNS_SUFFIX and "." not in nome:
        nomes.insert(0, f"{nome}.{settings.DNS_SUFFIX}")
    for candidato in nomes:
        try:
            info = await asyncio.wait_for(
                loop.getaddrinfo(candidato, None, family=socket.AF_INET, type=socket.SOCK_STREAM), 5)
        except (OSError, asyncio.TimeoutError, UnicodeError):
            continue
        if info:
            return list(dict.fromkeys(i[4][0] for i in info))
    return []


async def pingar(ip):
    for privilegiado in (False, True):
        try:
            return (await async_ping(ip, count=2, interval=0.3, timeout=1, privileged=privilegiado)).is_alive
        except Exception as e:  # sem permissão para este tipo de socket, rede inalcançável...
            log.debug("ping %s (privilegiado=%s): %s", ip, privilegiado, e)
    return False


async def porta_aberta(ip, porta):
    try:
        _, escritor = await asyncio.wait_for(asyncio.open_connection(ip, porta), 1.5)
    except (OSError, asyncio.TimeoutError):
        return False
    escritor.close()
    try:
        await escritor.wait_closed()
    except OSError:
        pass
    return True


async def testar(ip):
    """Método que respondeu, ou '' se nada respondeu."""
    if await pingar(ip):
        return "ping"
    abertas = await asyncio.gather(*(porta_aberta(ip, p) for p in settings.MONITOR_PORTAS))
    return next((f"porta {p}" for p, ok in zip(settings.MONITOR_PORTAS, abertas) if ok), "")


async def verificar_alvo(alvo):
    resolvidos = await resolver(alvo.nome) if alvo.nome else []
    divergente = bool(alvo.ip and resolvidos and alvo.ip not in resolvidos)
    resolvido = (alvo.ip if alvo.ip in resolvidos else resolvidos[0]) if resolvidos else None
    enderecos = list(dict.fromkeys(a for a in (alvo.ip, resolvido) if a))
    if not enderecos:
        return Resultado(alvo.pk, None, detalhe=alvo.motivo or "nome não encontrado no DNS")
    for endereco in enderecos:
        metodo = await testar(endereco)
        if metodo:
            detalhe = f"respondeu em {endereco}"
            return Resultado(alvo.pk, True, metodo, resolvido, divergente, detalhe)
    return Resultado(alvo.pk, False, "", resolvido, divergente, "sem resposta a ping e portas TCP")


async def _verificar_todos(alvos):
    limite = asyncio.Semaphore(max(1, settings.MONITOR_CONCORRENCIA))

    async def um(alvo):
        async with limite:
            try:
                return await verificar_alvo(alvo)
            except Exception as e:
                log.exception("falha ao verificar equipamento %s", alvo.pk)
                return Resultado(alvo.pk, None, detalhe=f"erro na verificação: {e}"[:200])

    return await asyncio.gather(*(um(a) for a in alvos))


@transaction.atomic
def gravar(resultado):
    from . import busca

    equipamento = Equipamento.objects.select_for_update().filter(pk=resultado.pk).first()
    if not equipamento:
        return None
    agora = timezone.now()
    status = StatusRede.objects.filter(equipamento=equipamento).first() or StatusRede(equipamento=equipamento)
    anterior, ip_anterior = status.online, status.ip_resolvido
    status.online = resultado.online
    status.metodo = resultado.metodo
    status.ultima_verificacao = agora
    if resultado.online:
        status.ultima_online = agora
    status.ip_resolvido = resultado.ip_resolvido
    status.ip_divergente = resultado.ip_divergente
    status.detalhe = resultado.detalhe[:200]
    status.save()
    if resultado.online is not None and resultado.online != anterior:
        EventoStatus.objects.create(equipamento=equipamento, quando=agora,
                                    online=resultado.online, metodo=resultado.metodo)
    if ip_anterior != status.ip_resolvido:
        busca.reindexar(equipamento)
    return status


def verificar(equipamentos):
    resultados = asyncio.run(_verificar_todos(montar_alvos(equipamentos)))
    for r in resultados:
        gravar(r)
    return resultados
