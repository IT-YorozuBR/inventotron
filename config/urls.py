from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from estoque.views import midia

admin.site.site_header = "Inventário de TI"
admin.site.site_title = "Inventário de TI"
admin.site.index_title = "Cadastros"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("entrar/", auth_views.LoginView.as_view(), name="login"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("estoque/", include("estoque.urls")),
    path("api/v1/", include("api.urls")),
    path("midia/<path:caminho>", midia, name="midia"),
    path("", include("inventario.urls")),
]
