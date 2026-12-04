from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from inventario import importador, leitura
from inventario.models import Importacao


class Command(BaseCommand):
    help = "Importa as planilhas de ./dados (ou os arquivos indicados). Pode ser repetido sem duplicar."

    def add_arguments(self, parser):
        parser.add_argument("arquivos", nargs="*", help="arquivos .xlsx/.csv (padrão: todos de ./dados)")
        parser.add_argument("--previa", action="store_true", help="só mostra o que seria feito")
        parser.add_argument("--detalhes", action="store_true", help="lista avisos e alterações")

    def handle(self, *args, arquivos, previa, detalhes, **options):
        caminhos = [Path(a) for a in arquivos] or importador.arquivos_da_pasta()
        if not caminhos:
            raise CommandError("Nenhuma planilha encontrada.")
        for c in caminhos:
            if not c.is_file() or c.suffix.lower() not in leitura.EXTENSOES:
                raise CommandError(f"Arquivo inválido: {c}")
        importacao = importador.criar_importacao("cli", caminhos=caminhos)
        try:
            if previa:
                r = importador.simular(importacao)
                Importacao.objects.filter(pk=importacao.pk).update(status=Importacao.Status.CANCELADA)
            else:
                importador.simular(importacao)
                r = importador.aplicar(importacao)
        except (leitura.ErroArquivo, importador.PreviaDesatualizada) as e:
            raise CommandError(str(e))
        w = self.stdout.write
        w(f"{'PRÉVIA (nada foi gravado)' if previa else 'Importação concluída'} — #{importacao.pk}")
        w("Arquivos: " + ", ".join(a["nome"] for a in importacao.arquivos))
        for nome, c in r["contagem"].items():
            w(f"  {nome}: {c['criados']} criados, {c['atualizados']} atualizados, {c['sem_mudanca']} sem mudança")
        w(f"  setores novos: {len(r['setores_novos'])}; manutenções novas: {r['manutencoes_novas']}")
        w(f"  não encontrados nas planilhas: {len(r['ausentes'])}")
        w(f"  linhas com erro: {r['erros']}; avisos: {r['avisos']}")
        if r["abas_ignoradas"]:
            w("  abas ignoradas: " + ", ".join(r["abas_ignoradas"]))
        for o in importacao.ocorrencias.all():
            if o.gravidade == "erro" or detalhes:
                w(f"  [{o.gravidade}] {o.arquivo} linha {o.linha}: {o.motivo}")
        if detalhes:
            for a in r["alterados"]:
                for m in a["mudancas"]:
                    w(f"  [mudou] {a['nome']}: {m['campo']}: '{m['de']}' -> '{m['para']}'")
            for a in r["ausentes"]:
                w(f"  [ausente] {a['tipo']}: {a['nome']}")
