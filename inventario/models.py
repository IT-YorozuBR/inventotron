from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import F, Func
from django.urls import reverse


class Origem(models.TextChoices):
    PLANILHA = "planilha", "Planilha"
    MANUAL = "manual", "Cadastro manual"


class Setor(models.Model):
    nome = models.CharField(max_length=100)
    chave = models.CharField(max_length=100, unique=True, editable=False)

    class Meta:
        ordering = ["nome"]
        verbose_name_plural = "setores"

    def clean(self):
        from django.core.exceptions import ValidationError

        from .normalizar import sem_acento

        if Setor.objects.filter(chave=sem_acento(self.nome)).exclude(pk=self.pk).exists():
            raise ValidationError({"nome": "Já existe um setor com este nome."})

    def save(self, *args, **kwargs):
        from .normalizar import sem_acento

        self.chave = sem_acento(self.nome)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nome

    def get_absolute_url(self):
        return reverse("setor", args=[self.pk])


class Rastreado(models.Model):
    """Registros que podem vir de planilha e sumir dela numa reimportação."""

    origem = models.CharField(max_length=10, choices=Origem.choices, default=Origem.MANUAL)
    ativo = models.BooleanField(
        "ativo", default=True,
        help_text="Desmarcado quando o registro não é encontrado na última importação.",
    )
    ausente_desde = models.DateTimeField("não encontrado desde", null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Pessoa(Rastreado):
    class Tipo(models.TextChoices):
        PESSOA = "pessoa", "Pessoa"
        GENERICA = "generica", "Conta genérica"

    matricula = models.CharField("matrícula", max_length=30, unique=True, null=True, blank=True)
    matricula_original = models.CharField("matrícula na planilha", max_length=30, blank=True)
    nome = models.CharField(max_length=150)
    login = models.CharField(max_length=80, blank=True)
    email = models.CharField("e-mail", max_length=254, blank=True)
    email_original = models.CharField("e-mail na planilha", max_length=254, blank=True)
    cargo = models.CharField(max_length=100, blank=True)
    setor = models.ForeignKey(Setor, models.SET_NULL, null=True, blank=True, related_name="pessoas")
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.PESSOA)
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ["nome"]

    def clean(self):
        self.matricula = self.matricula or None

    def save(self, *args, **kwargs):
        self.matricula = self.matricula or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.nome} ({self.matricula})" if self.matricula else self.nome

    def get_absolute_url(self):
        return reverse("pessoa", args=[self.pk])


class ApelidoPessoa(models.Model):
    """Como uma pessoa aparece na planilha de equipamentos (login ou nome)."""

    class Status(models.TextChoices):
        AUTOMATICO = "auto", "Vinculado automaticamente"
        CONFERIR = "conferir", "Vinculado, conferir"
        PENDENTE = "pendente", "Pendente de confirmação"
        CONFIRMADO = "confirmado", "Confirmado"

    chave = models.CharField("identificador na planilha", max_length=150, unique=True)
    nome_planilha = models.CharField("texto na planilha", max_length=150, blank=True)
    pessoa = models.ForeignKey(Pessoa, models.CASCADE, related_name="apelidos")
    status = models.CharField(max_length=12, choices=Status.choices)
    candidatos = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["chave"]
        verbose_name = "apelido de pessoa"
        verbose_name_plural = "apelidos de pessoas"

    def __str__(self):
        return self.chave


class Equipamento(Rastreado):
    hostname = models.CharField("nome da máquina", max_length=100)
    patrimonio = models.CharField("patrimônio", max_length=50, blank=True)
    tipo = models.CharField(max_length=40, blank=True)
    marca = models.CharField(max_length=60, blank=True)
    modelo = models.CharField(max_length=100, blank=True)
    numero_serie = models.CharField("número de série", max_length=80, blank=True)
    mac = models.CharField("endereço MAC", max_length=17, blank=True)
    memoria_gb = models.PositiveIntegerField("memória (GB)", null=True, blank=True)
    propriedade = models.CharField(max_length=20, blank=True, help_text="Empresa ou Alugado")
    situacao = models.CharField("situação", max_length=30, blank=True)
    setor = models.ForeignKey(Setor, models.SET_NULL, null=True, blank=True, related_name="equipamentos")
    ip = models.GenericIPAddressField("IP cadastrado", null=True, blank=True)
    observacoes = models.TextField("observações", blank=True)
    data_aquisicao = models.DateField("data de aquisição", null=True, blank=True)
    usuario_planilha = models.CharField("usuário (texto da planilha)", max_length=200, blank=True)
    pessoas = models.ManyToManyField(Pessoa, through="Vinculo", related_name="equipamentos")

    class Meta:
        ordering = ["hostname", "numero_serie"]
        permissions = [("importar", "Pode importar planilhas")]

    def __str__(self):
        return self.hostname

    def get_absolute_url(self):
        return reverse("equipamento", args=[self.pk])


class Vinculo(models.Model):
    equipamento = models.ForeignKey(Equipamento, models.CASCADE, related_name="vinculos")
    pessoa = models.ForeignKey(Pessoa, models.CASCADE, related_name="vinculos")
    apelido = models.ForeignKey(
        ApelidoPessoa, models.SET_NULL, null=True, blank=True, editable=False, related_name="vinculos"
    )
    origem = models.CharField(max_length=10, choices=Origem.choices, default=Origem.MANUAL)

    class Meta:
        verbose_name = "vínculo"
        constraints = [models.UniqueConstraint(fields=["equipamento", "pessoa"], name="vinculo_unico")]

    def __str__(self):
        return f"{self.equipamento} ↔ {self.pessoa}"


class HistoricoUso(models.Model):
    """Quem usou cada máquina e quando. Mantido automaticamente a partir dos vínculos (historico.py)."""

    equipamento = models.ForeignKey(Equipamento, models.CASCADE, related_name="historico_uso", verbose_name="máquina")
    pessoa = models.ForeignKey(Pessoa, models.SET_NULL, null=True, blank=True, related_name="historico_uso")
    pessoa_nome = models.CharField("nome da pessoa", max_length=150, editable=False,
                                   help_text="Guardado para o histórico sobreviver à exclusão da pessoa.")
    inicio = models.DateTimeField("início")
    fim = models.DateTimeField(null=True, blank=True, help_text="Vazio: usuário atual.")
    inicio_desconhecido = models.BooleanField(
        "início desconhecido", default=False, editable=False,
        help_text="O vínculo já existia quando o histórico começou a ser registrado.")
    origem = models.CharField(max_length=10, choices=Origem.choices, editable=False)
    importacao = models.ForeignKey("Importacao", models.SET_NULL, null=True, blank=True, editable=False,
                                   related_name="+", verbose_name="importação")
    usuario = models.ForeignKey("auth.User", models.SET_NULL, null=True, blank=True, editable=False,
                                related_name="+", verbose_name="alterado por")

    class Meta:
        ordering = [F("fim").desc(nulls_first=True), "-inicio"]
        verbose_name = "histórico de uso"
        verbose_name_plural = "histórico de uso"
        constraints = [models.UniqueConstraint(fields=["equipamento", "pessoa"], condition=models.Q(fim__isnull=True),
                                               name="historico_uso_aberto_unico")]

    def __str__(self):
        return f"{self.equipamento} ↔ {self.pessoa_nome}"


class Manutencao(models.Model):
    equipamento = models.ForeignKey(Equipamento, models.CASCADE, related_name="manutencoes")
    data = models.DateTimeField(null=True, blank=True)
    categoria = models.CharField(max_length=40, blank=True)
    tipo = models.CharField(max_length=40, blank=True)
    descricao = models.TextField("descrição", blank=True)

    class Meta:
        ordering = [F("data").desc(nulls_last=True)]
        verbose_name = "manutenção"
        verbose_name_plural = "manutenções"

    def __str__(self):
        return f"{self.equipamento}: {self.tipo or 'manutenção'}"


class StatusRede(models.Model):
    equipamento = models.OneToOneField(Equipamento, models.CASCADE, related_name="status_rede")
    online = models.BooleanField(null=True)
    metodo = models.CharField("método", max_length=20, blank=True)
    ultima_verificacao = models.DateTimeField("última verificação", null=True)
    ultima_online = models.DateTimeField("última vez online", null=True)
    ip_resolvido = models.GenericIPAddressField("IP resolvido (DNS)", null=True, blank=True)
    ip_divergente = models.BooleanField("IP cadastrado desatualizado", default=False)
    detalhe = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "status de rede"
        verbose_name_plural = "status de rede"

    def __str__(self):
        return str(self.equipamento)


class EventoStatus(models.Model):
    equipamento = models.ForeignKey(Equipamento, models.CASCADE, related_name="eventos_status")
    quando = models.DateTimeField()
    online = models.BooleanField()
    metodo = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["-quando"]
        verbose_name = "evento de status"
        verbose_name_plural = "eventos de status"


class DadosExternos(models.Model):
    """Reservado para integrações futuras (Microsoft Graph/Intune). Ainda não preenchido."""

    equipamento = models.ForeignKey(Equipamento, models.CASCADE, related_name="dados_externos")
    fonte = models.CharField(max_length=30)
    id_externo = models.CharField(max_length=100, blank=True)
    ultimo_checkin = models.DateTimeField(null=True, blank=True)
    usuario_logado = models.CharField(max_length=254, blank=True)
    numero_serie = models.CharField(max_length=80, blank=True)
    bruto = models.JSONField(default=dict, blank=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["equipamento", "fonte"], name="fonte_unica")]


class Importacao(models.Model):
    class Status(models.TextChoices):
        PREVIA = "previa", "Aguardando confirmação"
        CONCLUIDA = "concluida", "Concluída"
        CANCELADA = "cancelada", "Cancelada"
        FALHOU = "falhou", "Falhou (nada foi gravado)"

    criada_em = models.DateTimeField(auto_now_add=True)
    concluida_em = models.DateTimeField(null=True, blank=True)
    usuario = models.ForeignKey("auth.User", models.SET_NULL, null=True, blank=True)
    origem = models.CharField(max_length=10)  # upload, pasta ou cli
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PREVIA)
    arquivos = models.JSONField(default=list)  # [{nome, caminho, sha256}]
    relatorio = models.JSONField(default=dict, blank=True)
    erro = models.TextField(blank=True)

    class Meta:
        ordering = ["-criada_em"]
        verbose_name = "importação"
        verbose_name_plural = "importações"

    def __str__(self):
        return f"Importação #{self.pk}"

    def get_absolute_url(self):
        return reverse("importacao", args=[self.pk])


class ImportacaoOcorrencia(models.Model):
    importacao = models.ForeignKey(Importacao, models.CASCADE, related_name="ocorrencias")
    arquivo = models.CharField(max_length=200)
    aba = models.CharField(max_length=100, blank=True)
    linha = models.PositiveIntegerField(null=True)
    gravidade = models.CharField(max_length=6)  # erro ou aviso
    motivo = models.CharField(max_length=500)
    conteudo = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-gravidade", "arquivo", "linha"]
        verbose_name = "ocorrência de importação"


class IndiceBusca(models.Model):
    """Uma linha por campo pesquisável. Mantido por busca.reindexar()."""

    tipo = models.CharField(max_length=15)  # pessoa, equipamento, setor, manutencao
    objeto_id = models.BigIntegerField()
    campo = models.CharField(max_length=40)
    valor = models.TextField()
    peso = models.PositiveSmallIntegerField(default=5)
    chave = models.BooleanField(default=False)  # identificador (permite ir direto ao registro)
    valor_norm = models.GeneratedField(
        expression=Func(F("valor"), function="public.f_normaliza"),
        output_field=models.TextField(),
        db_persist=True,
    )

    class Meta:
        indexes = [
            GinIndex(fields=["valor_norm"], opclasses=["gin_trgm_ops"], name="busca_trgm"),
            models.Index(fields=["tipo", "objeto_id"], name="busca_objeto"),
        ]
