from django.contrib import admin
from django.utils import timezone

from . import pessoas
from .models import (ApelidoPessoa, Equipamento, EventoStatus, HistoricoUso, Importacao, ImportacaoOcorrencia,
                     Manutencao, Origem, Pessoa, Setor, StatusRede, Vinculo)


@admin.action(description="Manter ativo (não marcar de novo na importação)", permissions=["change"])
def manter_ativo(modeladmin, request, queryset):
    for obj in queryset:
        obj.ativo, obj.ausente_desde, obj.origem = True, None, Origem.MANUAL
        obj.save()


@admin.action(description="Marcar como inativo", permissions=["change"])
def marcar_inativo(modeladmin, request, queryset):
    for obj in queryset:
        obj.ativo, obj.ausente_desde = False, obj.ausente_desde or timezone.now()
        obj.save()


class VinculoInline(admin.TabularInline):
    model = Vinculo
    extra = 0
    autocomplete_fields = ["pessoa", "equipamento"]
    readonly_fields = ["origem"]


class ManutencaoInline(admin.TabularInline):
    model = Manutencao
    extra = 0


@admin.register(Setor)
class SetorAdmin(admin.ModelAdmin):
    search_fields = ["nome"]


@admin.register(Pessoa)
class PessoaAdmin(admin.ModelAdmin):
    list_display = ["nome", "matricula", "email", "setor", "tipo", "ativo"]
    list_filter = ["ativo", "tipo", "origem", "setor"]
    search_fields = ["nome", "matricula", "email", "login"]
    readonly_fields = ["origem", "ausente_desde", "matricula_original", "email_original"]
    inlines = [VinculoInline]
    actions = [manter_ativo, marcar_inativo]


@admin.register(Equipamento)
class EquipamentoAdmin(admin.ModelAdmin):
    list_display = ["hostname", "tipo", "modelo", "numero_serie", "ip", "setor", "situacao", "ativo"]
    list_filter = ["ativo", "tipo", "situacao", "propriedade", "marca", "setor", "origem"]
    search_fields = ["hostname", "numero_serie", "mac", "patrimonio", "ip", "pessoas__nome"]
    readonly_fields = ["origem", "ausente_desde", "usuario_planilha"]
    inlines = [VinculoInline, ManutencaoInline]
    actions = [manter_ativo, marcar_inativo]


@admin.register(ApelidoPessoa)
class ApelidoAdmin(admin.ModelAdmin):
    list_display = ["chave", "nome_planilha", "pessoa", "status"]
    list_filter = ["status"]
    search_fields = ["chave", "pessoa__nome", "pessoa__matricula"]
    autocomplete_fields = ["pessoa"]
    readonly_fields = ["chave", "nome_planilha", "candidatos"]

    def has_add_permission(self, request):
        return False

    def save_model(self, request, obj, form, change):
        destino, status = obj.pessoa, obj.status
        original = ApelidoPessoa.objects.get(pk=obj.pk)
        if destino.pk != original.pessoa_id:
            pessoas.reatribuir(original, destino)
        else:
            original.status = status
            original.save()


class SomenteLeitura(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class OcorrenciaInline(admin.TabularInline):
    model = ImportacaoOcorrencia
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Importacao)
class ImportacaoAdmin(SomenteLeitura):
    list_display = ["id", "criada_em", "usuario", "origem", "status"]
    list_filter = ["status", "origem"]
    inlines = [OcorrenciaInline]


@admin.register(StatusRede)
class StatusRedeAdmin(SomenteLeitura):
    list_display = ["equipamento", "online", "metodo", "ip_resolvido", "ip_divergente", "ultima_online"]
    list_filter = ["online", "ip_divergente"]


@admin.register(EventoStatus)
class EventoStatusAdmin(SomenteLeitura):
    list_display = ["equipamento", "quando", "online", "metodo"]


@admin.register(HistoricoUso)
class HistoricoUsoAdmin(admin.ModelAdmin):
    """Criado sozinho a partir dos vínculos. Aqui só se corrigem as datas (ex.: a troca real foi antes
    da importação que a detectou)."""

    list_display = ["equipamento", "pessoa_nome", "inicio", "fim", "origem", "importacao", "usuario"]
    list_filter = ["origem", ("fim", admin.EmptyFieldListFilter)]
    search_fields = ["equipamento__hostname", "pessoa_nome", "pessoa__matricula"]
    date_hierarchy = "inicio"
    fields = ["equipamento", "pessoa", "pessoa_nome", "inicio", "fim", "inicio_desconhecido", "origem",
              "importacao", "usuario"]
    readonly_fields = ["equipamento", "pessoa", "pessoa_nome", "inicio_desconhecido", "origem", "importacao",
                       "usuario"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
