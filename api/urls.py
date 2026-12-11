from django.urls import path

from . import views

app_name = "api"

urlpatterns = [
    path("eu/", views.eu, name="eu"),
    path("indice/", views.indice, name="indice"),
    path("status/", views.status, name="status"),
    path("maquinas/<int:pk>/", views.maquina, name="maquina"),
    path("pessoas/<int:pk>/", views.pessoa, name="pessoa"),
]
