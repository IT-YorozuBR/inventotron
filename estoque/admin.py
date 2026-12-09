from django.contrib import admin

from inventario.admin import SomenteLeitura

from . import saldos
from .models import Categoria, Documento, Item, Local, Movimentacao, Unidade


@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    search_fields = ["nome"]


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ["nome", "marca", "modelo", "categoria", "controle", "estoque_minimo", "disponivel",
                    "em_uso", "com_defeito", "ativo"]
    list_filter = ["ativo", "controle", "categoria"]
    search_fields = ["nome", "marca", "modelo", "unidades__numero_serie", "unidades__patrimonio"]
    autocomplete_fields = ["categoria"]

    def get_queryset(self, request):
        return saldos.com_saldos(super().get_queryset(request).select_related("categoria"))

    @admin.display(description="disponível", ordering="disponivel")
    def disponivel(self, obj):
        return obj.disponivel

    @admin.display(description="em uso", ordering="em_uso")
    def em_uso(self, obj):
        return obj.em_uso

    @admin.display(description="com defeito", ordering="com_defeito")
    def com_defeito(self, obj):
        return obj.com_defeito


@admin.register(Unidade)
class UnidadeAdmin(admin.ModelAdmin):
    """Unidades nascem numa entrada; aqui só se corrige série, patrimônio e observações."""

    list_display = ["item", "numero_serie", "patrimonio", "local"]
    list_filter = ["local__tipo", "item__categoria"]
    search_fields = ["numero_serie", "patrimonio", "item__nome", "local__pessoa__nome"]
    readonly_fields = ["item", "local", "criada_em"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class MovimentacaoInline(admin.TabularInline):
    model = Movimentacao
    fk_name = "documento"
    extra = 0
    can_delete = False
    fields = ["item", "unidade", "quantidade", "origem", "destino", "custo_unitario", "estado", "estorno_de"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Documento)
class DocumentoAdmin(SomenteLeitura):
    list_display = ["id", "tipo", "data", "fornecedor", "nota_fiscal", "motivo", "registrado_por", "registrado_em"]
    list_filter = ["tipo"]
    date_hierarchy = "data"
    search_fields = ["nota_fiscal", "fornecedor", "motivo", "observacao", "movimentacoes__item__nome"]
    inlines = [MovimentacaoInline]


@admin.register(Movimentacao)
class MovimentacaoAdmin(SomenteLeitura):
    list_display = ["id", "documento", "item", "unidade", "quantidade", "origem", "destino", "custo_unitario"]
    list_filter = ["documento__tipo", "item__categoria"]
    search_fields = ["item__nome", "unidade__numero_serie", "unidade__patrimonio", "destino__pessoa__nome",
                     "origem__pessoa__nome"]
    list_select_related = ["documento", "item", "unidade", "origem__pessoa", "origem__setor",
                           "origem__equipamento", "destino__pessoa", "destino__setor", "destino__equipamento"]


@admin.register(Local)
class LocalAdmin(SomenteLeitura):
    list_display = ["__str__", "tipo"]
    list_filter = ["tipo"]
    search_fields = ["pessoa__nome", "setor__nome", "equipamento__hostname"]
