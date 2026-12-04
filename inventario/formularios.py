"""Formulários de cadastro usados nas telas (o Django Admin continua disponível)."""
from django import forms
from django.db import transaction
from django.utils import timezone

from . import normalizar as nz
from .models import Equipamento, Manutencao, Origem, Pessoa, Setor, Vinculo


def valores_de(modelo, campo):
    return list(modelo.objects.exclude(**{campo: ""}).order_by(campo).values_list(campo, flat=True).distinct())


class Base(forms.ModelForm):
    sugestoes = {}  # campo -> valores iniciais além dos que já existem

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.listas = {}
        for campo, fixos in self.sugestoes.items():
            self.fields[campo].widget.attrs["list"] = f"lista-{campo}"
            self.listas[campo] = sorted(set(fixos) | set(valores_de(self._meta.model, campo)))

    def salvar_ativo(self, obj):
        if obj.ativo:
            obj.ausente_desde = None
        elif not obj.ausente_desde:
            obj.ausente_desde = timezone.now()


class EquipamentoForm(Base):
    sugestoes = {"tipo": ["Notebook", "Desktop", "Servidor", "Mini PC", "Tablet"],
                 "marca": [], "modelo": [], "propriedade": ["Empresa", "Alugado"],
                 "situacao": ["Em uso", "Disponível"]}
    mac = forms.CharField(label="Endereço MAC", required=False, max_length=30)
    usuarios = forms.ModelMultipleChoiceField(
        label="Usuários", queryset=Pessoa.objects.all(), required=False,
        widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Equipamento
        fields = ["hostname", "tipo", "marca", "modelo", "numero_serie", "patrimonio", "memoria_gb", "mac",
                  "ip", "propriedade", "situacao", "setor", "data_aquisicao", "observacoes", "ativo"]
        widgets = {"data_aquisicao": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "observacoes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        atuais = set(self.instance.vinculos.values_list("pessoa_id", flat=True)) if self.instance.pk else set()
        self.fields["usuarios"].initial = list(atuais)
        marcados = {str(v) for v in (self.data.getlist("usuarios") if self.is_bound else atuais)}
        pessoas = sorted(Pessoa.objects.all(), key=lambda p: (str(p.pk) not in marcados, nz.sem_acento(p.nome)))
        self.fields["usuarios"].choices = [(p.pk, str(p)) for p in pessoas]

    def clean_hostname(self):
        valor = nz.texto(self.cleaned_data["hostname"])
        return valor if " " in valor else valor.upper()

    def clean_numero_serie(self):
        return nz.texto(self.cleaned_data["numero_serie"]).upper()

    def clean_mac(self):
        valor, ok = nz.mac(self.cleaned_data["mac"])
        if not ok:
            raise forms.ValidationError("MAC inválido. Use 12 dígitos hexadecimais.")
        return valor

    def clean(self):
        dados = super().clean()
        nome, serie, mac = dados.get("hostname"), dados.get("numero_serie"), dados.get("mac")
        if nome:
            iguais = Equipamento.objects.filter(hostname__iexact=nome).exclude(pk=self.instance.pk)
            if iguais.filter(numero_serie__iexact=serie or "", mac__iexact=mac or "").exists():
                raise forms.ValidationError(
                    "Já existe uma máquina com este nome, série e MAC. Edite a existente.")
        return dados

    @transaction.atomic
    def save(self, commit=True):
        obj = super().save(commit=False)
        self.salvar_ativo(obj)
        obj.save()
        escolhidos = {p.pk for p in self.cleaned_data["usuarios"]}
        atuais = set(obj.vinculos.values_list("pessoa_id", flat=True))
        Vinculo.objects.filter(equipamento=obj, pessoa_id__in=atuais - escolhidos).delete()
        for pk in escolhidos - atuais:
            Vinculo.objects.create(equipamento=obj, pessoa_id=pk, origem=Origem.MANUAL)
        return obj


class PessoaForm(Base):
    sugestoes = {"cargo": []}

    class Meta:
        model = Pessoa
        fields = ["nome", "matricula", "tipo", "setor", "cargo", "email", "login", "observacoes", "ativo"]
        widgets = {"email": forms.EmailInput, "observacoes": forms.Textarea(attrs={"rows": 3})}

    def clean_matricula(self):
        return nz.matricula(self.cleaned_data["matricula"]) or None

    def save(self, commit=True):
        obj = super().save(commit=False)
        self.salvar_ativo(obj)
        obj.save()
        return obj


class SetorForm(Base):
    class Meta:
        model = Setor
        fields = ["nome"]


class ManutencaoForm(Base):
    sugestoes = {"categoria": ["Hardware", "Software", "Limpeza"], "tipo": ["Preventiva", "Corretiva"]}

    class Meta:
        model = Manutencao
        fields = ["equipamento", "data", "categoria", "tipo", "descricao"]
        widgets = {"data": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "descricao": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["equipamento"].label = "Máquina"
        self.fields["equipamento"].label_from_instance = (
            lambda e: f"{e.hostname} · {e.numero_serie}" if e.numero_serie else e.hostname)
        if not self.instance.pk:
            self.initial.setdefault("data", timezone.localtime().replace(second=0, microsecond=0))
