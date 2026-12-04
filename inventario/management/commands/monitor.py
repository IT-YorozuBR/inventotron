import logging
import signal
import sys
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from inventario import monitoramento
from inventario.models import Equipamento

log = logging.getLogger("monitor")


class Command(BaseCommand):
    help = "Verifica periodicamente quais máquinas estão online."

    def add_arguments(self, parser):
        parser.add_argument("--uma-vez", action="store_true", help="faz um ciclo e termina")

    def handle(self, *args, uma_vez, **options):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        intervalo = max(30, settings.MONITOR_INTERVALO_MINUTOS * 60)
        while True:
            inicio = time.monotonic()
            try:
                close_old_connections()
                resultados = monitoramento.verificar(list(Equipamento.objects.filter(ativo=True)))
                log.info("ciclo: %d máquinas, %d online, %d offline, %d sem verificação, %.1fs",
                         len(resultados), sum(r.online is True for r in resultados),
                         sum(r.online is False for r in resultados), sum(r.online is None for r in resultados),
                         time.monotonic() - inicio)
            except Exception:
                log.exception("falha no ciclo de verificação")
                if uma_vez:
                    raise
            if uma_vez:
                return
            time.sleep(max(5, intervalo - (time.monotonic() - inicio)))
