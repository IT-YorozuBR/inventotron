"""Testes do estoque: saldo, bloqueios, devolução, transferência, baixa, ajuste e estorno."""
import threading
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection, transaction
from django.db.models import Q
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from inventario import perfis
from inventario.models import Equipamento, Pessoa, Setor

from . import saldos, servicos
from .models import Categoria, Documento, Item, Local, Movimentacao, Unidade
from .servicos import Linha, MovimentacaoInvalida


def criar_item(nome="Mouse USB", controle=Item.Controle.QUANTIDADE, minimo=0, **extra):
    categoria, _ = Categoria.objects.get_or_create(nome="Periféricos")
    return Item.objects.create(nome=nome, categoria=categoria, controle=controle, estoque_minimo=minimo, **extra)


class Base(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("admin-teste", password="senha-de-teste-123")
        self.setor = Setor.objects.create(nome="Logística")
        self.joao = Pessoa.objects.create(nome="João Fictício", matricula="YAB001", setor=self.setor)
        self.maria = Pessoa.objects.create(nome="Maria Teste", matricula="YAB002", setor=self.setor)
        self.mouse = criar_item(minimo=3)
        self.posse_joao = Local.posse(pessoa=self.joao, setor=self.setor)
        self.posse_maria = Local.posse(pessoa=self.maria, setor=self.setor)

    def entrar(self, item=None, quantidade=10, custo=None, **kw):
        return servicos.entrada(self.admin, [Linha(item or self.mouse, quantidade, custo_unitario=custo)], **kw)

    def entregar(self, quantidade, item=None, destino=None, **kw):
        return servicos.entrega(self.admin, destino or self.posse_joao, [Linha(item or self.mouse, quantidade)], **kw)

    def saldos_de(self, item=None):
        i = saldos.com_saldos(Item.objects.filter(pk=(item or self.mouse).pk)).get()
        return i.disponivel, i.em_uso, i.com_defeito, i.status


class SaldoTest(Base):
    def test_sem_movimentacao_e_zerado(self):
        self.assertEqual(self.saldos_de(), (0, 0, 0, saldos.Status.ZERADO))

    def test_entrada_e_entrega(self):
        self.entrar(quantidade=10)
        self.entrar(quantidade=5)
        self.assertEqual(self.saldos_de(), (15, 0, 0, saldos.Status.OK))
        self.entregar(4)
        self.entregar(2, destino=self.posse_maria)
        self.assertEqual(self.saldos_de(), (9, 6, 0, saldos.Status.OK))
        self.assertEqual(saldos.saldo(self.mouse, self.posse_joao), 4)
        self.assertEqual(saldos.saldo(self.mouse, Local.estoque()), 9)

    def test_status_baixo_e_zerado(self):
        self.entrar(quantidade=3)
        self.assertEqual(self.saldos_de()[3], saldos.Status.OK)  # igual ao mínimo ainda está OK
        self.entregar(1)
        self.assertEqual(self.saldos_de()[3], saldos.Status.BAIXO)
        self.entregar(2)
        self.assertEqual(self.saldos_de()[3], saldos.Status.ZERADO)

    def test_saldos_de_varios_itens_numa_consulta(self):
        teclado = criar_item("Teclado ABNT2")
        self.entrar(quantidade=5)
        self.entrar(teclado, quantidade=2)
        self.entregar(1, item=teclado)
        with self.assertNumQueries(1):
            resultado = {i.nome: (i.disponivel, i.em_uso) for i in saldos.com_saldos(Item.objects.all())}
        self.assertEqual(resultado, {"Mouse USB": (5, 0), "Teclado ABNT2": (1, 1)})

    def test_posses_por_pessoa_e_setor(self):
        self.entrar(quantidade=10)
        self.entregar(3)
        self.entregar(2, destino=self.posse_maria)
        servicos.devolucao(self.admin, self.posse_joao, [Linha(self.mouse, 1)])
        self.assertEqual(saldos.posses(), {(self.mouse.pk, self.posse_joao.pk): 2,
                                           (self.mouse.pk, self.posse_maria.pk): 2})
        self.assertEqual(saldos.posses(filtro=Q(pessoa=self.maria)), {(self.mouse.pk, self.posse_maria.pk): 2})
        servicos.devolucao(self.admin, self.posse_joao, [Linha(self.mouse, 2)])
        self.assertNotIn((self.mouse.pk, self.posse_joao.pk), saldos.posses())

    def test_custo_e_opcional(self):
        doc = self.entrar(quantidade=2)
        self.assertIsNone(doc.movimentacoes.get().custo_unitario)
        doc = self.entrar(quantidade=2, custo=Decimal("39.90"), fornecedor="Fornecedor X", nota_fiscal="123")
        self.assertEqual(doc.movimentacoes.get().custo_unitario, Decimal("39.90"))


class BloqueioTest(Base):
    def test_entrega_sem_saldo_e_bloqueada(self):
        self.entrar(quantidade=2)
        with self.assertRaisesMessage(MovimentacaoInvalida, "Saldo insuficiente de Mouse USB: há 2"):
            self.entregar(3)
        self.assertEqual(self.saldos_de()[:2], (2, 0))
        self.assertFalse(Documento.objects.filter(tipo=Documento.Tipo.ENTREGA).exists())

    def test_mesmo_item_repetido_no_lancamento_soma(self):
        self.entrar(quantidade=3)
        with self.assertRaises(MovimentacaoInvalida):
            servicos.entrega(self.admin, self.posse_joao, [Linha(self.mouse, 2), Linha(self.mouse, 2)])
        self.assertEqual(self.saldos_de()[0], 3)  # nada gravado: a transação inteira é desfeita

    def test_quantidade_e_data_invalidas(self):
        self.entrar(quantidade=3)
        with self.assertRaises(MovimentacaoInvalida):
            self.entregar(0)
        with self.assertRaisesMessage(MovimentacaoInvalida, "futura"):
            self.entregar(1, data=timezone.localdate() + timedelta(days=1))

    def test_entrega_retroativa(self):
        self.entrar(quantidade=3)
        doc = self.entregar(1, data=timezone.localdate() - timedelta(days=200))
        self.assertEqual(doc.data, timezone.localdate() - timedelta(days=200))

    def test_item_inativo_nao_entra_nem_sai(self):
        self.entrar(quantidade=3)
        self.mouse.ativo = False
        self.mouse.save()
        with self.assertRaisesMessage(MovimentacaoInvalida, "inativo"):
            self.entregar(1)


class DevolucaoTransferenciaTest(Base):
    def setUp(self):
        super().setUp()
        self.entrar(quantidade=10)
        self.entregar(3)

    def test_devolucao_em_bom_estado_volta_ao_saldo(self):
        servicos.devolucao(self.admin, self.posse_joao, [Linha(self.mouse, 2)])
        self.assertEqual(self.saldos_de()[:3], (9, 1, 0))

    def test_devolucao_com_defeito_fica_fora_do_saldo(self):
        servicos.devolucao(self.admin, self.posse_joao, [Linha(self.mouse, 1)], estado="defeito")
        self.assertEqual(self.saldos_de()[:3], (7, 2, 1))

    def test_nao_devolve_mais_do_que_tem(self):
        with self.assertRaisesMessage(MovimentacaoInvalida, "há 3"):
            servicos.devolucao(self.admin, self.posse_joao, [Linha(self.mouse, 4)])

    def test_transferencia(self):
        servicos.transferencia(self.admin, self.posse_joao, self.posse_maria, [Linha(self.mouse, 2)])
        self.assertEqual(saldos.saldo(self.mouse, self.posse_joao), 1)
        self.assertEqual(saldos.saldo(self.mouse, self.posse_maria), 2)
        self.assertEqual(self.saldos_de()[:2], (7, 3))  # não passa pelo estoque

    def test_transferencia_sem_saldo_na_origem(self):
        with self.assertRaises(MovimentacaoInvalida):
            servicos.transferencia(self.admin, self.posse_maria, self.posse_joao, [Linha(self.mouse, 1)])
        with self.assertRaises(MovimentacaoInvalida):
            servicos.transferencia(self.admin, self.posse_joao, self.posse_joao, [Linha(self.mouse, 1)])

    def test_baixa_exige_motivo_e_sai_de_qualquer_local(self):
        with self.assertRaisesMessage(MovimentacaoInvalida, "motivo"):
            servicos.baixa(self.admin, Local.estoque(), [Linha(self.mouse, 1)], motivo=" ")
        servicos.devolucao(self.admin, self.posse_joao, [Linha(self.mouse, 1)], estado="defeito")
        servicos.baixa(self.admin, Local.defeito(), [Linha(self.mouse, 1)], motivo="Defeito sem conserto")
        servicos.baixa(self.admin, self.posse_joao, [Linha(self.mouse, 1)], motivo="Perda")
        self.assertEqual(self.saldos_de()[:3], (7, 1, 0))


class AjusteTest(Base):
    def test_ajuste_para_mais_e_para_menos(self):
        self.entrar(quantidade=10)
        servicos.ajuste(self.admin, self.mouse, 12, justificativa="Contagem de dezembro")
        self.assertEqual(self.saldos_de()[0], 12)
        servicos.ajuste(self.admin, self.mouse, 7, justificativa="Contagem de dezembro")
        self.assertEqual(self.saldos_de()[0], 7)
        self.assertEqual(Documento.objects.filter(tipo=Documento.Tipo.AJUSTE).count(), 2)

    def test_ajuste_exige_justificativa_e_diferenca(self):
        self.entrar(quantidade=10)
        with self.assertRaises(MovimentacaoInvalida):
            servicos.ajuste(self.admin, self.mouse, 5, justificativa="")
        with self.assertRaisesMessage(MovimentacaoInvalida, "nada a ajustar"):
            servicos.ajuste(self.admin, self.mouse, 10, justificativa="Contagem")


class EstornoTest(Base):
    def test_estorno_de_entrada(self):
        doc = self.entrar(quantidade=10)
        servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="Lançada em dobro")
        self.assertEqual(self.saldos_de()[0], 0)
        self.assertEqual(Movimentacao.objects.count(), 2)  # o original continua no histórico

    def test_estorno_de_entrega_devolve_ao_estoque(self):
        self.entrar(quantidade=10)
        doc = self.entregar(4)
        servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="Pessoa errada")
        self.assertEqual(self.saldos_de()[:2], (10, 0))

    def test_nao_estorna_duas_vezes_nem_estorno(self):
        doc = self.entrar(quantidade=10)
        estorno = servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="Erro")
        with self.assertRaisesMessage(MovimentacaoInvalida, "já foi estornada"):
            servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="Erro")
        with self.assertRaisesMessage(MovimentacaoInvalida, "não pode ser estornado"):
            servicos.estornar(self.admin, estorno.movimentacoes.all(), justificativa="Erro")

    def test_estorno_bloqueado_se_o_saldo_ja_foi_usado(self):
        doc = self.entrar(quantidade=5)
        self.entregar(4)
        with self.assertRaisesMessage(MovimentacaoInvalida, "Saldo insuficiente"):
            servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="Erro")

    def test_estorno_exige_justificativa(self):
        doc = self.entrar(quantidade=5)
        with self.assertRaises(MovimentacaoInvalida):
            servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="")


class SerializadoTest(Base):
    def setUp(self):
        super().setUp()
        self.monitor = criar_item("Monitor 24", controle=Item.Controle.SERIALIZADO)
        self.pc = Equipamento.objects.create(hostname="PC-EXP-07")

    def entrar_unidades(self, *series):
        return servicos.entrada(self.admin, [Linha(self.monitor, numero_serie=s, custo_unitario=Decimal("800"))
                                             for s in series], nota_fiscal="NF 1")

    def test_entrada_cria_unidades_e_entrega_move(self):
        self.entrar_unidades("abc1", "ABC2")
        self.assertEqual(self.saldos_de(self.monitor)[:2], (2, 0))
        unidade = Unidade.objects.get(numero_serie="ABC1")
        self.assertEqual(unidade.local, Local.estoque())
        destino = Local.posse(pessoa=self.joao, setor=self.setor, equipamento=self.pc)
        servicos.entrega(self.admin, destino, [Linha(self.monitor, unidade=unidade)])
        unidade.refresh_from_db()
        self.assertEqual(unidade.local, destino)
        self.assertEqual(self.saldos_de(self.monitor)[:2], (1, 1))

    def test_exige_unidade_e_local_certo(self):
        self.entrar_unidades("ABC1")
        unidade = Unidade.objects.get()
        with self.assertRaisesMessage(MovimentacaoInvalida, "escolha a unidade"):
            servicos.entrega(self.admin, self.posse_joao, [Linha(self.monitor)])
        with self.assertRaisesMessage(MovimentacaoInvalida, "está em"):
            servicos.devolucao(self.admin, self.posse_joao, [Linha(self.monitor, unidade=unidade)])
        with self.assertRaisesMessage(MovimentacaoInvalida, "informe o número de série"):
            servicos.entrada(self.admin, [Linha(self.monitor)])
        with self.assertRaisesMessage(MovimentacaoInvalida, "não tem número de série"):
            servicos.entrada(self.admin, [Linha(self.mouse, numero_serie="X")])

    def test_serie_repetida_e_bloqueada_mas_unidade_baixada_pode_voltar(self):
        self.entrar_unidades("ABC1")
        with self.assertRaisesMessage(MovimentacaoInvalida, "já está cadastrado"):
            self.entrar_unidades("abc1")
        unidade = Unidade.objects.get()
        servicos.baixa(self.admin, Local.estoque(), [Linha(self.monitor, unidade=unidade)],
                       motivo="Enviado para conserto")
        self.entrar_unidades("ABC1")
        self.assertEqual(Unidade.objects.count(), 1)
        self.assertEqual(self.saldos_de(self.monitor)[0], 1)

    def test_estorno_de_entrega_de_unidade(self):
        self.entrar_unidades("ABC1")
        unidade = Unidade.objects.get()
        doc = servicos.entrega(self.admin, self.posse_joao, [Linha(self.monitor, unidade=unidade)])
        servicos.estornar(self.admin, doc.movimentacoes.all(), justificativa="Erro")
        unidade.refresh_from_db()
        self.assertEqual(unidade.local, Local.estoque())

    def test_ajuste_nao_vale_para_item_individual(self):
        with self.assertRaisesMessage(MovimentacaoInvalida, "controlado por unidade"):
            servicos.ajuste(self.admin, self.monitor, 3, justificativa="Contagem")

    def test_controle_nao_muda_depois_de_movimentar(self):
        self.entrar_unidades("ABC1")
        self.monitor.controle = Item.Controle.QUANTIDADE
        with self.assertRaises(ValidationError):
            self.monitor.full_clean()


class ImutavelTest(Base):
    def test_movimentacao_nao_altera_nem_apaga(self):
        mov = self.entrar(quantidade=1).movimentacoes.get()
        with self.assertRaises(ValidationError):
            mov.save()
        with self.assertRaises(ValidationError):
            mov.delete()
        # Nem por fora do modelo: o banco recusa.
        for comando in (lambda: Movimentacao.objects.filter(pk=mov.pk).update(quantidade=5),
                        lambda: Movimentacao.objects.filter(pk=mov.pk).delete()):
            with self.assertRaises(DatabaseError), transaction.atomic():
                comando()
        self.assertEqual(Movimentacao.objects.get(pk=mov.pk).quantidade, 1)


class PermissaoTest(Base):
    def setUp(self):
        super().setUp()
        perfis.configurar()

    def usuario(self, grupo):
        u = User.objects.create_user(grupo.lower().replace(" ", "-"), password="senha-de-teste-123")
        u.groups.add(Group.objects.get(name=grupo))
        return User.objects.get(pk=u.pk)

    def test_operador_registra_mas_nao_baixa_ajusta_nem_estorna(self):
        operador = self.usuario(perfis.OPERADOR_ESTOQUE)
        doc = servicos.entrada(operador, [Linha(self.mouse, 5)])
        servicos.entrega(operador, self.posse_joao, [Linha(self.mouse, 1)])
        servicos.devolucao(operador, self.posse_joao, [Linha(self.mouse, 1)])
        with self.assertRaises(PermissionDenied):
            servicos.baixa(operador, Local.estoque(), [Linha(self.mouse, 1)], motivo="Perda")
        with self.assertRaises(PermissionDenied):
            servicos.ajuste(operador, self.mouse, 3, justificativa="Contagem")
        with self.assertRaises(PermissionDenied):
            servicos.estornar(operador, doc.movimentacoes.all(), justificativa="Erro")
        self.assertTrue(operador.has_perm("estoque.view_item"))
        self.assertFalse(operador.has_perm("estoque.add_item"))

    def test_consulta_so_ve_e_administrador_faz_tudo(self):
        consulta = self.usuario(perfis.CONSULTA)
        with self.assertRaises(PermissionDenied):
            servicos.entrada(consulta, [Linha(self.mouse, 5)])
        self.assertTrue(consulta.has_perm("estoque.view_movimentacao"))
        administrador = self.usuario(perfis.ADMINISTRADOR)
        for permissao in ("registrar", "baixar", "ajustar", "estornar", "importar_estoque", "add_item",
                          "change_categoria", "view_movimentacao"):
            self.assertTrue(administrador.has_perm(f"estoque.{permissao}"), permissao)
        for permissao in ("add_movimentacao", "change_movimentacao", "delete_movimentacao", "delete_documento"):
            self.assertFalse(administrador.has_perm(f"estoque.{permissao}"), permissao)


class ConcorrenciaTest(TransactionTestCase):
    """Duas entregas simultâneas do último item: só uma passa."""

    def test_ultimo_item_nao_sai_duas_vezes(self):
        admin = User.objects.create_superuser("admin-teste", password="senha-de-teste-123")
        item = criar_item("Headset")
        servicos.entrada(admin, [Linha(item, 1)])
        destinos = [Local.posse(pessoa=Pessoa.objects.create(nome=f"Pessoa {n}")) for n in range(2)]
        barreira, resultados = threading.Barrier(2), []

        def entregar(destino):
            try:
                barreira.wait()
                servicos.entrega(admin, destino, [Linha(item, 1)])
                resultados.append("ok")
            except MovimentacaoInvalida:
                resultados.append("bloqueada")
            finally:
                connection.close()

        threads = [threading.Thread(target=entregar, args=(d,)) for d in destinos]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(resultados), ["bloqueada", "ok"])
        self.assertEqual(saldos.saldo(item, Local.estoque()), 0)


class TelasTest(Base):
    """Telas de lançamento e lista de estoque."""

    def setUp(self):
        super().setUp()
        perfis.configurar()
        self.client.force_login(self.admin)

    def test_paginas_abrem(self):
        self.entrar(quantidade=5)
        doc = self.entregar(2)
        paginas = [reverse("estoque:itens"), reverse("estoque:item", args=[self.mouse.pk]),
                   reverse("estoque:novo_item"), reverse("estoque:editar_item", args=[self.mouse.pk]),
                   reverse("estoque:ajuste", args=[self.mouse.pk]), reverse("estoque:entrada"),
                   reverse("estoque:entrega") + f"?pessoa={self.joao.pk}&item={self.mouse.pk}",
                   reverse("estoque:devolucao"), reverse("estoque:devolucao") + f"?pessoa={self.joao.pk}",
                   reverse("estoque:transferencia") + f"?setor={self.setor.pk}",
                   reverse("estoque:baixa") + "?local=estoque", reverse("estoque:lancamentos") + "?q=mouse&de=2020-01-01",
                   reverse("estoque:lancamento", args=[doc.pk])]
        for url in paginas:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        lista = self.client.get(reverse("estoque:itens"))
        self.assertContains(lista, "Mouse USB")
        self.assertContains(lista, "status-ok")
        self.assertEqual(self.client.get(reverse("estoque:itens") + "?exportar=1")["Content-Type"],
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    def test_filtro_por_situacao_e_texto(self):
        criar_item("Teclado ABNT2")
        self.entrar(quantidade=5)
        r = self.client.get(reverse("estoque:itens") + "?status=zerado")
        self.assertContains(r, "Teclado")
        self.assertNotContains(r, "Mouse USB")
        r = self.client.get(reverse("estoque:itens") + "?q=teclado")
        self.assertContains(r, "Teclado")
        self.assertNotContains(r, "Mouse USB")

    def test_cadastrar_item_com_categoria_nova(self):
        r = self.client.post(reverse("estoque:novo_item"), {
            "nome": "Cabo HDMI", "categoria_nome": "Cabos", "marca": "", "modelo": "2m", "unidade": "un",
            "controle": "quantidade", "estoque_minimo": "5", "observacoes": "", "ativo": "on"})
        item = Item.objects.get(nome="Cabo HDMI")
        self.assertRedirects(r, item.get_absolute_url())
        self.assertEqual(item.categoria.nome, "Cabos")
        r = self.client.post(reverse("estoque:novo_item"), {
            "nome": "cabo hdmi", "categoria_nome": "cabos", "modelo": "2M", "unidade": "un",
            "controle": "quantidade", "estoque_minimo": "0", "ativo": "on"})
        self.assertContains(r, "Já existe um item")
        self.assertEqual(Categoria.objects.filter(chave="cabos").count(), 1)

    def test_entrada_com_varias_linhas_e_custo_opcional(self):
        monitor = criar_item("Monitor 24", controle=Item.Controle.SERIALIZADO)
        r = self.client.post(reverse("estoque:entrada"), {
            "data": timezone.localdate().isoformat(), "fornecedor": "Loja X", "nota_fiscal": "123",
            "item": [self.mouse.pk, monitor.pk, ""], "quantidade": ["10", "", ""], "custo": ["", "1.234,50", ""],
            "series": ["", "SN1\nSN2 ; PAT-9", ""]})
        doc = Documento.objects.get(tipo="entrada")
        self.assertRedirects(r, doc.get_absolute_url())
        self.assertEqual(self.saldos_de()[0], 10)
        self.assertEqual(self.saldos_de(monitor)[0], 2)
        self.assertEqual(Unidade.objects.get(numero_serie="SN2").patrimonio, "PAT-9")
        self.assertEqual(doc.movimentacoes.filter(item=monitor).first().custo_unitario, Decimal("1234.50"))

    def test_entrada_invalida_nao_grava(self):
        r = self.client.post(reverse("estoque:entrada"), {
            "data": timezone.localdate().isoformat(), "item": [self.mouse.pk], "quantidade": ["abc"],
            "custo": ["x"], "series": [""]})
        self.assertContains(r, "Nada foi gravado")
        self.assertFalse(Documento.objects.exists())

    def test_entrega_bloqueada_sem_saldo_mostra_mensagem(self):
        self.entrar(quantidade=1)
        r = self.client.post(reverse("estoque:entrega"), {
            "pessoa": self.joao.pk, "setor": self.setor.pk, "data": timezone.localdate().isoformat(),
            "motivo": "Novo colaborador", "entregue_por": self.admin.pk,
            "escolha": [f"i:{self.mouse.pk}"], "quantidade": ["2"]})
        self.assertContains(r, "Saldo insuficiente de Mouse USB: há 1")
        self.assertEqual(self.saldos_de()[:2], (1, 0))

    def test_entrega_e_devolucao_pelas_telas(self):
        self.entrar(quantidade=5)
        pc = Equipamento.objects.create(hostname="PC-07")
        r = self.client.post(reverse("estoque:entrega"), {
            "pessoa": self.joao.pk, "setor": self.setor.pk, "equipamento": pc.pk,
            "data": timezone.localdate().isoformat(), "motivo": "Novo colaborador", "entregue_por": self.admin.pk,
            "escolha": [f"i:{self.mouse.pk}"], "quantidade": ["3"]})
        doc = Documento.objects.get(tipo="entrega")
        self.assertRedirects(r, doc.get_absolute_url())
        local = Local.objects.get(pessoa=self.joao, equipamento=pc)
        self.assertEqual(saldos.saldo(self.mouse, local), 3)
        chave = f"q-{local.pk}-{self.mouse.pk}"
        r = self.client.post(reverse("estoque:devolucao") + f"?pessoa={self.joao.pk}", {
            chave: "2", f"e-{chave}": "defeito", "data": timezone.localdate().isoformat()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.saldos_de()[:3], (2, 1, 2))
        r = self.client.post(reverse("estoque:devolucao") + f"?pessoa={self.joao.pk}", {
            chave: "5", "data": timezone.localdate().isoformat()})
        self.assertContains(r, "há 1 com")

    def test_transferencia_e_baixa_pelas_telas(self):
        self.entrar(quantidade=5)
        self.entregar(2)
        chave = f"q-{self.posse_joao.pk}-{self.mouse.pk}"
        r = self.client.post(reverse("estoque:transferencia") + f"?pessoa={self.joao.pk}", {
            chave: "1", "pessoa": self.maria.pk, "setor": self.setor.pk, "data": timezone.localdate().isoformat()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(saldos.saldo(self.mouse, self.posse_maria), 1)
        estoque = Local.estoque()
        r = self.client.post(reverse("estoque:baixa") + "?local=estoque", {
            f"q-{estoque.pk}-{self.mouse.pk}": "1", "motivo": "Perda", "data": timezone.localdate().isoformat()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.saldos_de()[0], 2)

    def test_estorno_pela_tela(self):
        doc = self.entrar(quantidade=5)
        r = self.client.post(reverse("estoque:estornar", args=[doc.pk]), {"justificativa": "Nota em dobro"})
        estorno = Documento.objects.get(tipo="estorno")
        self.assertRedirects(r, estorno.get_absolute_url())
        self.assertEqual(self.saldos_de()[0], 0)
        self.assertNotContains(self.client.get(doc.get_absolute_url()), "Estornar este lançamento")

    def test_ajuste_pela_tela(self):
        self.entrar(quantidade=5)
        r = self.client.post(reverse("estoque:ajuste", args=[self.mouse.pk]), {
            "contado": "3", "justificativa": "Contagem", "data": timezone.localdate().isoformat()})
        self.assertRedirects(r, self.mouse.get_absolute_url())
        self.assertEqual(self.saldos_de()[0], 3)

    def test_busca_de_pessoas_e_maquinas(self):
        from inventario import busca

        busca.reindexar_tudo()
        r = self.client.get(reverse("estoque:buscar_pessoas") + "?q=joao")
        self.assertContains(r, "João Fictício")
        self.assertContains(r, f'data-setor="{self.setor.pk}"')
        self.assertNotContains(r, "Maria")
        r = self.client.get(reverse("estoque:buscar_pessoas") + "?q=YAB002")
        self.assertContains(r, "Maria")

    def test_permissoes_das_telas(self):
        consulta = User.objects.create_user("consulta-tela", password="senha-de-teste-123")
        consulta.groups.add(Group.objects.get(name=perfis.CONSULTA))
        self.client.force_login(consulta)
        self.assertEqual(self.client.get(reverse("estoque:itens")).status_code, 200)
        for nome in ("entrada", "entrega", "devolucao", "transferencia", "baixa", "novo_item"):
            self.assertEqual(self.client.get(reverse(f"estoque:{nome}")).status_code, 403, nome)
        operador = User.objects.create_user("operador-tela", password="senha-de-teste-123")
        operador.groups.add(Group.objects.get(name=perfis.OPERADOR_ESTOQUE))
        self.client.force_login(operador)
        self.assertEqual(self.client.get(reverse("estoque:entrega")).status_code, 200)
        self.assertEqual(self.client.get(reverse("estoque:baixa")).status_code, 403)
        self.assertEqual(self.client.get(reverse("estoque:ajuste", args=[self.mouse.pk])).status_code, 403)

    def test_arquivos_so_dentro_da_pasta(self):
        self.assertEqual(self.client.get("/midia/../../etc/passwd").status_code, 404)
        self.assertEqual(self.client.get("/midia/estoque/nao-existe.pdf").status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get("/midia/estoque/x.pdf").status_code, 302)  # exige login
