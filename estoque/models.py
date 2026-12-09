"""Estoque de TI.

O saldo nunca é gravado: é sempre calculado a partir das movimentações (ver saldos.py).
Cada movimentação leva uma quantidade de um Local para outro. Movimentações não são
alteradas nem apagadas; a correção é feita com um estorno (servicos.estornar).
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.urls import reverse

from inventario.models import Equipamento, Pessoa, Setor
from inventario.normalizar import sem_acento


class Categoria(models.Model):
    nome = models.CharField(max_length=80)
    chave = models.CharField(max_length=80, unique=True, editable=False)

    class Meta:
        ordering = ["nome"]

    def clean(self):
        if Categoria.objects.filter(chave=sem_acento(self.nome)).exclude(pk=self.pk).exists():
            raise ValidationError({"nome": "Já existe uma categoria com este nome."})

    def save(self, *args, **kwargs):
        self.nome = self.nome.strip()
        self.chave = sem_acento(self.nome)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nome


class Item(models.Model):
    class Medida(models.TextChoices):
        UN = "un", "unidade"
        CX = "cx", "caixa"
        PCT = "pct", "pacote"
        M = "m", "metro"

    class Controle(models.TextChoices):
        QUANTIDADE = "quantidade", "Por quantidade"
        SERIALIZADO = "serializado", "Individual (nº de série / patrimônio)"

    nome = models.CharField(max_length=120)
    categoria = models.ForeignKey(Categoria, models.PROTECT, related_name="itens")
    marca = models.CharField(max_length=60, blank=True)
    modelo = models.CharField(max_length=100, blank=True)
    unidade = models.CharField(max_length=4, choices=Medida.choices, default=Medida.UN)
    controle = models.CharField(max_length=12, choices=Controle.choices, default=Controle.QUANTIDADE,
                                help_text="Individual: cada unidade tem número de série e/ou patrimônio.")
    estoque_minimo = models.PositiveIntegerField("estoque mínimo", default=0)
    foto = models.ImageField(upload_to="estoque/itens/", blank=True)
    observacoes = models.TextField("observações", blank=True)
    ativo = models.BooleanField(default=True, help_text="Itens inativos não aparecem nos lançamentos de entrada e entrega.")
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nome", "marca", "modelo"]
        verbose_name = "item"
        verbose_name_plural = "itens"
        constraints = [models.UniqueConstraint(Lower("nome"), Lower("marca"), Lower("modelo"), name="item_unico")]
        permissions = [
            ("registrar", "Pode registrar entradas, entregas, devoluções e transferências"),
            ("baixar", "Pode registrar baixas e descartes"),
            ("ajustar", "Pode fazer ajustes de inventário"),
            ("estornar", "Pode estornar movimentações"),
            ("importar_estoque", "Pode importar o estoque inicial"),
        ]

    @property
    def serializado(self):
        return self.controle == self.Controle.SERIALIZADO

    def clean(self):
        if self.pk:
            antes = Item.objects.filter(pk=self.pk).values_list("controle", flat=True).first()
            if antes and antes != self.controle and self.movimentacoes.exists():
                raise ValidationError({"controle": "O tipo de controle não pode mudar depois de haver movimentações."})
        repetido = (Item.objects.filter(nome__iexact=self.nome.strip(), marca__iexact=self.marca.strip(),
                                        modelo__iexact=self.modelo.strip()).exclude(pk=self.pk))
        if repetido.exists():
            raise ValidationError("Já existe um item com este nome, marca e modelo.")

    def save(self, *args, **kwargs):
        self.nome, self.marca, self.modelo = self.nome.strip(), self.marca.strip(), self.modelo.strip()
        super().save(*args, **kwargs)

    def descricao(self):
        return " ".join(p for p in (self.nome, self.marca, self.modelo) if p)

    def __str__(self):
        return self.descricao()

    def get_absolute_url(self):
        return reverse("estoque:item", args=[self.pk])


class Local(models.Model):
    """Onde uma quantidade está. "posse" é a combinação pessoa/setor/máquina de uma entrega."""

    class Tipo(models.TextChoices):
        ESTOQUE = "estoque", "Em estoque"
        DEFEITO = "defeito", "Com defeito (fora do saldo)"
        POSSE = "posse", "Em uso"
        EXTERNO = "externo", "Fora (fornecedor, descarte)"

    tipo = models.CharField(max_length=8, choices=Tipo.choices)
    pessoa = models.ForeignKey(Pessoa, models.PROTECT, null=True, blank=True, related_name="locais_estoque")
    setor = models.ForeignKey(Setor, models.PROTECT, null=True, blank=True, related_name="locais_estoque")
    equipamento = models.ForeignKey(Equipamento, models.PROTECT, null=True, blank=True,
                                    related_name="locais_estoque", verbose_name="máquina")

    class Meta:
        verbose_name = "local"
        verbose_name_plural = "locais"
        constraints = [
            models.UniqueConstraint(fields=["tipo", "pessoa", "setor", "equipamento"], nulls_distinct=False,
                                    name="local_unico"),
            models.CheckConstraint(
                condition=(Q(tipo="posse") & (Q(pessoa__isnull=False) | Q(setor__isnull=False)
                                              | Q(equipamento__isnull=False)))
                | (~Q(tipo="posse") & Q(pessoa__isnull=True, setor__isnull=True, equipamento__isnull=True)),
                name="local_coerente"),
        ]

    @classmethod
    def fixo(cls, tipo):
        assert tipo != cls.Tipo.POSSE
        return cls.objects.get_or_create(tipo=tipo, pessoa=None, setor=None, equipamento=None)[0]

    @classmethod
    def estoque(cls):
        return cls.fixo(cls.Tipo.ESTOQUE)

    @classmethod
    def defeito(cls):
        return cls.fixo(cls.Tipo.DEFEITO)

    @classmethod
    def externo(cls):
        return cls.fixo(cls.Tipo.EXTERNO)

    @classmethod
    def posse(cls, pessoa=None, setor=None, equipamento=None):
        if not (pessoa or setor or equipamento):
            raise ValidationError("Informe a pessoa, o setor ou a máquina.")
        return cls.objects.get_or_create(tipo=cls.Tipo.POSSE, pessoa=pessoa, setor=setor, equipamento=equipamento)[0]

    def __str__(self):
        if self.tipo != self.Tipo.POSSE:
            return self.get_tipo_display()
        partes = [str(o) for o in (self.pessoa, self.setor, self.equipamento) if o]
        return " · ".join(partes)


class Documento(models.Model):
    """Um lançamento: agrupa as movimentações de uma mesma nota, entrega ou devolução."""

    class Tipo(models.TextChoices):
        SALDO_INICIAL = "saldo_inicial", "Saldo inicial"
        ENTRADA = "entrada", "Entrada"
        ENTREGA = "entrega", "Entrega"
        DEVOLUCAO = "devolucao", "Devolução"
        TRANSFERENCIA = "transferencia", "Transferência"
        BAIXA = "baixa", "Baixa / descarte"
        AJUSTE = "ajuste", "Ajuste de inventário"
        ESTORNO = "estorno", "Estorno"

    tipo = models.CharField(max_length=14, choices=Tipo.choices)
    data = models.DateField(help_text="Data em que aconteceu (pode ser anterior ao registro).")
    fornecedor = models.CharField(max_length=120, blank=True)
    nota_fiscal = models.CharField("nota fiscal / pedido", max_length=60, blank=True)
    anexo = models.FileField("anexo da nota", upload_to="estoque/notas/%Y/", blank=True)
    motivo = models.CharField(max_length=120, blank=True)
    observacao = models.TextField("observação", blank=True)
    entregue_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True, blank=True,
                                     related_name="+", verbose_name="entregue por")
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="+",
                                       verbose_name="registrado por")
    registrado_em = models.DateTimeField("registrado em", auto_now_add=True)

    class Meta:
        ordering = ["-data", "-pk"]
        verbose_name = "lançamento"
        verbose_name_plural = "lançamentos"
        indexes = [models.Index(fields=["tipo", "data"], name="documento_tipo_data")]

    def __str__(self):
        return f"{self.get_tipo_display()} #{self.pk} ({self.data:%d/%m/%Y})"

    def get_absolute_url(self):
        return reverse("estoque:lancamento", args=[self.pk])

    def resumo(self):
        """'2 × Mouse USB, Monitor 24 (S/N X)' — use com movimentacoes pré-carregadas."""
        partes = []
        for m in self.movimentacoes.all():
            partes.append(f"{m.item} ({m.unidade.identificacao()})" if m.unidade else f"{m.quantidade} × {m.item}")
        return ", ".join(partes)

    def envolvidos(self):
        """Pessoas/setores/máquinas de origem ou destino."""
        nomes = []
        for m in self.movimentacoes.all():
            for local in (m.origem, m.destino):
                if local.tipo == Local.Tipo.POSSE and str(local) not in nomes:
                    nomes.append(str(local))
        return ", ".join(nomes)


class Unidade(models.Model):
    """Uma unidade de item serializado. O local é cópia do destino da última movimentação dela."""

    item = models.ForeignKey(Item, models.PROTECT, related_name="unidades")
    numero_serie = models.CharField("número de série", max_length=80, blank=True)
    patrimonio = models.CharField("patrimônio", max_length=50, blank=True)
    local = models.ForeignKey(Local, models.PROTECT, related_name="unidades", editable=False)
    observacoes = models.TextField("observações", blank=True)
    criada_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item", "numero_serie", "patrimonio"]
        verbose_name = "unidade"
        constraints = [
            models.UniqueConstraint(fields=["item", "numero_serie"], condition=~Q(numero_serie=""),
                                    name="unidade_serie_unica"),
            models.UniqueConstraint(fields=["patrimonio"], condition=~Q(patrimonio=""),
                                    name="unidade_patrimonio_unico"),
            models.CheckConstraint(condition=~Q(numero_serie="") | ~Q(patrimonio=""), name="unidade_identificada"),
        ]

    def save(self, *args, **kwargs):
        self.numero_serie = self.numero_serie.strip().upper()
        self.patrimonio = self.patrimonio.strip().upper()
        super().save(*args, **kwargs)

    def identificacao(self):
        partes = []
        if self.numero_serie:
            partes.append(f"S/N {self.numero_serie}")
        if self.patrimonio:
            partes.append(f"Pat. {self.patrimonio}")
        return " · ".join(partes)

    def __str__(self):
        return f"{self.item} ({self.identificacao()})"

    def get_absolute_url(self):
        return reverse("estoque:item", args=[self.item_id]) + f"#unidade-{self.pk}"


class Movimentacao(models.Model):
    class Estado(models.TextChoices):
        BOM = "bom", "Bom"
        DEFEITO = "defeito", "Com defeito"

    documento = models.ForeignKey(Documento, models.PROTECT, related_name="movimentacoes")
    item = models.ForeignKey(Item, models.PROTECT, related_name="movimentacoes")
    unidade = models.ForeignKey(Unidade, models.PROTECT, null=True, blank=True, related_name="movimentacoes")
    quantidade = models.PositiveIntegerField()
    origem = models.ForeignKey(Local, models.PROTECT, related_name="saidas")
    destino = models.ForeignKey(Local, models.PROTECT, related_name="entradas")
    custo_unitario = models.DecimalField("custo unitário", max_digits=12, decimal_places=2, null=True, blank=True)
    estado = models.CharField(max_length=8, choices=Estado.choices, blank=True)
    estorno_de = models.OneToOneField("self", models.PROTECT, null=True, blank=True, related_name="estorno",
                                      verbose_name="estorno de")

    class Meta:
        ordering = ["-documento__data", "-pk"]
        verbose_name = "movimentação"
        verbose_name_plural = "movimentações"
        constraints = [
            models.CheckConstraint(condition=Q(quantidade__gt=0), name="movimentacao_quantidade_positiva"),
            models.CheckConstraint(condition=~Q(origem=F("destino")), name="movimentacao_origem_destino"),
            models.CheckConstraint(condition=Q(unidade__isnull=True) | Q(quantidade=1),
                                   name="movimentacao_unidade_uma"),
        ]
        indexes = [
            models.Index(fields=["item", "origem"], name="movimentacao_item_origem"),
            models.Index(fields=["item", "destino"], name="movimentacao_item_destino"),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Movimentações não podem ser alteradas. Use um estorno.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Movimentações não podem ser apagadas. Use um estorno.")

    def __str__(self):
        return f"{self.documento.get_tipo_display()}: {self.quantidade} × {self.item}"
