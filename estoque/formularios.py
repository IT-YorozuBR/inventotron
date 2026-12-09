"""Formulários do estoque. As linhas de itens dos lançamentos são lidas em linhas.py."""
from pathlib import Path

from django import forms
from django.contrib.auth.models import User
from django.utils import timezone

from inventario.models import Equipamento, Pessoa, Setor
from inventario.normalizar import sem_acento

from .models import Categoria, Documento, Item, Movimentacao

TAMANHO_FOTO = 5 * 1024 * 1024
TAMANHO_ANEXO = 10 * 1024 * 1024
EXTENSOES_ANEXO = {".pdf", ".jpg", ".jpeg", ".png"}

MOTIVOS_ENTREGA = ["Novo colaborador", "Substituição", "Defeito", "Upgrade", "Empréstimo", "Outro"]
MOTIVOS_BAIXA = ["Defeito sem conserto", "Perda", "Furto", "Obsoleto", "Enviado ao fornecedor", "Outro"]
MOTIVOS_TRANSFERENCIA = ["Mudança de setor", "Substituição", "Remanejamento", "Outro"]


def _data(rotulo="Data"):
    return forms.DateField(label=rotulo, initial=timezone.localdate,
                           widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


def _valores(modelo, campo):
    return list(modelo.objects.exclude(**{campo: ""}).order_by(campo).values_list(campo, flat=True).distinct())


class ItemForm(forms.ModelForm):
    categoria_nome = forms.CharField(label="Categoria", max_length=80,
                                     widget=forms.TextInput(attrs={"list": "lista-categorias"}),
                                     help_text="Escolha uma existente ou digite uma nova.")

    class Meta:
        model = Item
        fields = ["nome", "categoria_nome", "marca", "modelo", "unidade", "controle", "estoque_minimo", "foto",
                  "observacoes", "ativo"]
        widgets = {"observacoes": forms.Textarea(attrs={"rows": 3}),
                   "marca": forms.TextInput(attrs={"list": "lista-marcas"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["categoria_nome"].initial = self.instance.categoria.nome
            if self.instance.movimentacoes.exists():
                self.fields["controle"].disabled = True
                self.fields["controle"].help_text = "Não pode mudar depois de haver movimentações."
        self.categorias = list(Categoria.objects.values_list("nome", flat=True))
        self.marcas = _valores(Item, "marca")

    def clean_foto(self):
        foto = self.cleaned_data.get("foto")
        if foto and getattr(foto, "size", 0) > TAMANHO_FOTO:
            raise forms.ValidationError("A foto deve ter até 5 MB.")
        return foto

    def clean_categoria_nome(self):
        nome = " ".join(self.cleaned_data["categoria_nome"].split())
        if not nome:
            raise forms.ValidationError("Informe a categoria.")
        return nome

    def _post_clean(self):
        nome = self.cleaned_data.get("categoria_nome")
        if nome:
            self.instance.categoria = (Categoria.objects.filter(chave=sem_acento(nome)).first()
                                       or Categoria(nome=nome))
        super()._post_clean()

    def save(self, commit=True):
        if not self.instance.categoria.pk:
            self.instance.categoria.save()
            self.instance.categoria_id = self.instance.categoria.pk
        return super().save(commit)


class CabecalhoEntrada(forms.Form):
    data = _data()
    fornecedor = forms.CharField(required=False, max_length=120,
                                 widget=forms.TextInput(attrs={"list": "lista-fornecedores"}))
    nota_fiscal = forms.CharField(label="Nota fiscal / pedido", required=False, max_length=60)
    anexo = forms.FileField(label="Anexo da nota (PDF ou imagem)", required=False)
    observacao = forms.CharField(label="Observação", required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fornecedores = _valores(Documento, "fornecedor")

    def clean_anexo(self):
        anexo = self.cleaned_data.get("anexo")
        if anexo:
            if Path(anexo.name).suffix.lower() not in EXTENSOES_ANEXO:
                raise forms.ValidationError("Envie PDF, JPG ou PNG.")
            if anexo.size > TAMANHO_ANEXO:
                raise forms.ValidationError("O anexo deve ter até 10 MB.")
        return anexo


class Destino(forms.Form):
    """Quem recebe: pessoa e/ou setor e/ou máquina (pessoa e máquina escolhidas por busca)."""

    pessoa = forms.ModelChoiceField(Pessoa.objects.all(), required=False, widget=forms.HiddenInput)
    setor = forms.ModelChoiceField(Setor.objects.all(), required=False, empty_label="(sem setor)")
    equipamento = forms.ModelChoiceField(Equipamento.objects.all(), required=False, widget=forms.HiddenInput)

    def clean(self):
        dados = super().clean()
        if not (dados.get("pessoa") or dados.get("setor") or dados.get("equipamento")):
            raise forms.ValidationError("Escolha a pessoa, o setor ou a máquina que recebe.")
        return dados


class CabecalhoEntrega(Destino):
    data = _data()
    motivo = forms.CharField(max_length=120, widget=forms.TextInput(attrs={"list": "lista-motivos"}))
    entregue_por = forms.ModelChoiceField(User.objects.filter(is_active=True).order_by("username"),
                                          label="Entregue por")
    observacao = forms.CharField(label="Observação", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    motivos = MOTIVOS_ENTREGA


class CabecalhoTransferencia(Destino):
    data = _data()
    motivo = forms.CharField(max_length=120, required=False, widget=forms.TextInput(attrs={"list": "lista-motivos"}))
    observacao = forms.CharField(label="Observação", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    motivos = MOTIVOS_TRANSFERENCIA


class CabecalhoDevolucao(forms.Form):
    data = _data()
    observacao = forms.CharField(label="Observação", required=False, widget=forms.Textarea(attrs={"rows": 2}))


class CabecalhoBaixa(forms.Form):
    data = _data()
    motivo = forms.CharField(max_length=120, widget=forms.TextInput(attrs={"list": "lista-motivos"}))
    observacao = forms.CharField(label="Observação", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    motivos = MOTIVOS_BAIXA


class AjusteForm(forms.Form):
    contado = forms.IntegerField(label="Quantidade contada em estoque", min_value=0)
    justificativa = forms.CharField(max_length=120)
    data = _data("Data da contagem")


class EstornoForm(forms.Form):
    justificativa = forms.CharField(max_length=120)


ESTADOS = Movimentacao.Estado.choices
