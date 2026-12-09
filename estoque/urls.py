from django.urls import path

from . import views

app_name = "estoque"

urlpatterns = [
    path("", views.itens, name="itens"),
    path("itens/novo/", views.cadastro_item, name="novo_item"),
    path("itens/<int:pk>/", views.item, name="item"),
    path("itens/<int:pk>/editar/", views.cadastro_item, name="editar_item"),
    path("itens/<int:pk>/ajuste/", views.ajuste, name="ajuste"),
    path("entrada/", views.entrada, name="entrada"),
    path("entrega/", views.entrega, name="entrega"),
    path("devolucao/", views.devolucao, name="devolucao"),
    path("transferencia/", views.transferencia, name="transferencia"),
    path("baixa/", views.baixa, name="baixa"),
    path("lancamentos/", views.lancamentos, name="lancamentos"),
    path("lancamentos/<int:pk>/", views.lancamento, name="lancamento"),
    path("lancamentos/<int:pk>/estornar/", views.estornar, name="estornar"),
    path("buscar/pessoas/", views.buscar_pessoas, name="buscar_pessoas"),
    path("buscar/maquinas/", views.buscar_maquinas, name="buscar_maquinas"),
]
