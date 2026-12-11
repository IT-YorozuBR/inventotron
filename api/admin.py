from django.contrib import admin, messages

from .models import TokenApi


@admin.register(TokenApi)
class TokenApiAdmin(admin.ModelAdmin):
    list_display = ["nome", "usuario", "inicio", "ativo", "criado_em", "ultimo_uso"]
    list_filter = ["ativo"]
    search_fields = ["nome", "usuario__username", "inicio"]
    readonly_fields = ["inicio", "criado_em", "ultimo_uso"]
    autocomplete_fields = ["usuario"]

    def get_readonly_fields(self, request, obj=None):
        # O dono de um token não muda: para outro usuário, crie outro token.
        return self.readonly_fields + (["usuario"] if obj else [])

    def save_model(self, request, obj, form, change):
        if change:
            return super().save_model(request, obj, form, change)
        novo, token = TokenApi.criar(obj.usuario, obj.nome)
        obj.pk = novo.pk
        messages.warning(request, f"Token criado. Copie agora, ele não será mostrado de novo: {token}")

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_add_permission = has_change_permission = has_delete_permission = (
        lambda self, request, obj=None: request.user.is_superuser)
