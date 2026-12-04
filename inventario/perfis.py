from django.contrib.auth.models import Group, Permission

CONSULTA = "Consulta"
ADMINISTRADOR = "Administrador"
# Histórico e dados gerados pelo sistema não são editáveis à mão.
SOMENTE_LEITURA = {"importacao", "importacaoocorrencia", "indicebusca", "eventostatus", "statusrede",
                   "dadosexternos"}
RESTRITOS = {"importacao", "importacaoocorrencia"}


def configurar():
    """Cria/atualiza os dois perfis. Idempotente."""
    consulta, _ = Group.objects.get_or_create(name=CONSULTA)
    administrador, _ = Group.objects.get_or_create(name=ADMINISTRADOR)
    todas = list(Permission.objects.filter(content_type__app_label="inventario").select_related("content_type"))
    consulta.permissions.set([p for p in todas
                              if p.codename.startswith("view_") and p.content_type.model not in RESTRITOS])
    administrador.permissions.set([p for p in todas
                                   if p.content_type.model not in SOMENTE_LEITURA
                                   or p.codename.startswith("view_")])
