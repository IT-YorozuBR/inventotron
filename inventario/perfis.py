from django.contrib.auth.models import Group, Permission

CONSULTA = "Consulta"
OPERADOR_ESTOQUE = "Operador de estoque"
ADMINISTRADOR = "Administrador"
APPS = ["inventario", "estoque"]
# Histórico e dados gerados pelo sistema não são editáveis à mão.
SOMENTE_LEITURA = {"importacao", "importacaoocorrencia", "indicebusca", "eventostatus", "statusrede",
                   "dadosexternos", "documento", "movimentacao", "local"}
RESTRITOS = {"importacao", "importacaoocorrencia"}
# Lançamentos do dia a dia no estoque (baixa, ajuste e estorno ficam com o Administrador).
OPERACAO_ESTOQUE = {"registrar"}


def configurar():
    """Cria/atualiza os perfis. Idempotente."""
    consulta, _ = Group.objects.get_or_create(name=CONSULTA)
    operador, _ = Group.objects.get_or_create(name=OPERADOR_ESTOQUE)
    administrador, _ = Group.objects.get_or_create(name=ADMINISTRADOR)
    todas = list(Permission.objects.filter(content_type__app_label__in=APPS).select_related("content_type"))
    leitura = [p for p in todas if p.codename.startswith("view_") and p.content_type.model not in RESTRITOS]
    consulta.permissions.set(leitura)
    operador.permissions.set(leitura + [p for p in todas if p.content_type.app_label == "estoque"
                                        and p.codename in OPERACAO_ESTOQUE])
    administrador.permissions.set([p for p in todas
                                   if p.content_type.model not in SOMENTE_LEITURA
                                   or p.codename.startswith("view_")])
