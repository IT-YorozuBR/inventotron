from django.urls import path

from . import listas, views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("buscar/", views.resultados, name="buscar"),
    path("maquinas/", listas.maquinas, name="lista_maquinas"),
    path("pessoas/", listas.pessoas, name="lista_pessoas"),
    path("setores/", listas.setores, name="lista_setores"),
    path("manutencoes/", listas.manutencoes, name="lista_manutencoes"),
    path("relatorios/", listas.relatorios, name="relatorios"),
    path("pessoas/<int:pk>/", views.pessoa, name="pessoa"),
    path("maquinas/<int:pk>/", views.equipamento, name="equipamento"),
    path("maquinas/<int:pk>/verificar/", views.verificar_agora, name="verificar"),
    path("setores/<int:pk>/", views.setor, name="setor"),
    path("importar/", views.importar, name="importar"),
    path("importacoes/<int:pk>/", views.importacao, name="importacao"),
    path("importacoes/<int:pk>/confirmar/", views.confirmar_importacao, name="confirmar_importacao"),
    path("importacoes/<int:pk>/arquivos/<int:indice>/", views.baixar_arquivo, name="baixar_arquivo"),
    path("pendencias/", views.pendencias, name="pendencias"),
    path("nao-encontrados/", views.ausentes, name="ausentes"),
    path("saude/", views.saude, name="saude"),
]

for secao in listas.CADASTROS:
    urlpatterns += [
        path(f"{secao}/novo/", listas.cadastro, {"secao": secao}, name=f"novo_{secao}"),
        path(f"{secao}/<int:pk>/editar/", listas.cadastro, {"secao": secao}, name=f"editar_{secao}"),
    ]
