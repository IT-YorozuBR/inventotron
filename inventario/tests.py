"""Testes com dados fictícios."""
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import openpyxl
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from . import busca, importador, monitoramento, normalizar as nz, perfis
from .models import (ApelidoPessoa, Equipamento, EventoStatus, HistoricoUso, Importacao, Manutencao, Pessoa,
                     Setor, StatusRede, Vinculo)
from .pessoas import reatribuir

CABECALHO = ["Tipo de Equipamento", "Nome da Máquina", "Marca", "Endereço MAC", "Número de série",
             "Modelo", "Memória", "Tipo", "Status", "Usuário", "Email", "Departamento", "Observações",
             "Data de Aquisição", "Data de Manutenção", "Categoria da Manutenção", "Tipo de Manutenção",
             "Descrição da Manutenção", "IP"]


def maquina(nome, serie="", mac="", usuario="", email="", setor="", ip="", memoria="16Gb", manut=None):
    return ["Notebook", nome, "Marca X", mac, serie, "Modelo Y", memoria, "Empresa", "Em uso", usuario,
            email, setor, "", "", manut, "", "Preventiva" if manut else "", "", ip]


COLABORADORES = [["YAB001134", "JOÃO PEDRO FICTÍCIO\xa0", "01/01/1990"],
                 ["YAB00002", "MARIA TESTE DA SILVA", ""],
                 ["YAB00003", "CARLOS EXEMPLO", ""]]

MAQUINAS = [
    maquina("PC-EXP-07", "SER001", "aa-bb-cc-dd-ee-01", "João Pedro Fictício", "joao.f@YAB", "LOGíSTICA",
            "10.0.0.7", manut="23/01/2026"),
    maquina("NB-02", "SER002", "AA:BB:CC:DD:EE:02", "Maria Silva", "maria.s@yab.com.br", "TI"),
    maquina("VM-AP", "V1", usuario="Servidor", setor="TI"),
    maquina("VM-AP", "V2", usuario="Servidor", setor="TI"),
    maquina("NB-03", "SER003", usuario="ana.x/bia.y", email="ana.x/bia.y", setor="TI"),
    maquina("NB-04", "SER004", usuario="Pessoa Desconhecida", email="]", ip="999.1.1.1"),
]


class Base(TestCase):
    def setUp(self):
        self.pasta = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.pasta, True)
        override = override_settings(DADOS_DIR=self.pasta / "dados", ARQUIVOS_DIR=self.pasta / "arquivos")
        override.enable()
        self.addCleanup(override.disable)
        (self.pasta / "dados").mkdir()
        perfis.configurar()

    def planilha(self, nome, cabecalho, linhas):
        wb = openpyxl.Workbook()
        wb.active.append(cabecalho)
        for linha in linhas:
            wb.active.append(linha)
        caminho = self.pasta / "dados" / nome
        wb.save(caminho)
        return caminho

    def planilhas(self, maquinas=MAQUINAS, colaboradores=COLABORADORES):
        return [self.planilha("colab.xlsx", ["MATRÍCULA", "COLABORADOR (A)", "NASCIMENTO"], colaboradores),
                self.planilha("equip.xlsx", CABECALHO, maquinas)]

    def importar(self, caminhos=None):
        i = importador.criar_importacao("cli", caminhos=caminhos or importador.arquivos_da_pasta())
        importador.simular(i)
        return importador.aplicar(i)

    def usuario(self, perfil):
        u = User.objects.create_user(perfil.lower(), password="senha-de-teste-123")
        u.groups.add(Group.objects.get(name=perfil))
        self.client.force_login(User.objects.get(pk=u.pk))
        return u


class NormalizacaoTest(TestCase):
    def test_valores(self):
        self.assertEqual(nz.matricula(" yab001134 "), "YAB01134")
        self.assertEqual(nz.matricula("eta  19"), "ETA 19")
        self.assertEqual(nz.mac("aa-bb-cc-dd-ee-ff"), ("AA:BB:CC:DD:EE:FF", True))
        self.assertEqual(nz.mac("xx")[1], False)
        self.assertEqual(nz.ip("10.0.0.999"), (None, False))
        for entrada in ("a.b@YAB", "a.b@yab.com.br", "A.B@Yab", "a.b"):
            self.assertEqual(nz.email(entrada)[0], "a.b@yorozu.com.br", entrada)
        self.assertEqual(nz.email("Administrador@IN0001")[0], "")
        self.assertEqual(nz.email("]")[0], "")
        self.assertEqual(nz.nome_setor("LOGíSTICA"), "Logística")
        self.assertEqual(nz.nome_setor("TI"), "TI")


class ImportacaoTest(Base):
    def test_importa_e_reimportar_nao_duplica(self):
        self.planilhas()
        self.importar()
        totais = (Equipamento.objects.count(), Pessoa.objects.count(), Vinculo.objects.count(),
                  Manutencao.objects.count(), Setor.objects.count())
        self.assertEqual(totais[0], 6)
        r = self.importar()
        self.assertEqual(totais, (Equipamento.objects.count(), Pessoa.objects.count(), Vinculo.objects.count(),
                                  Manutencao.objects.count(), Setor.objects.count()))
        for contagem in r["contagem"].values():
            self.assertEqual((contagem["criados"], contagem["atualizados"]), (0, 0), r["alterados"])

    def test_vinculos_e_normalizacao(self):
        self.planilhas()
        self.importar()
        joao = Pessoa.objects.get(matricula="YAB01134")
        self.assertEqual(joao.nome, "João Pedro Fictício")
        self.assertEqual(joao.email, "joao.f@yorozu.com.br")
        self.assertEqual(joao.setor.nome, "Logística")
        self.assertEqual(list(joao.equipamentos.values_list("hostname", flat=True)), ["PC-EXP-07"])
        self.assertEqual(ApelidoPessoa.objects.get(chave="maria.s").status, "conferir")
        self.assertEqual(Equipamento.objects.get(hostname="NB-03").pessoas.count(), 2)
        self.assertIsNone(Equipamento.objects.get(hostname="NB-04").ip)

    def test_previa_nao_grava(self):
        self.planilhas()
        i = importador.criar_importacao("cli", caminhos=importador.arquivos_da_pasta())
        r = importador.simular(i)
        self.assertEqual(r["contagem"]["equipamentos"]["criados"], 6)
        self.assertEqual(Equipamento.objects.count(), 0)
        self.assertEqual(Pessoa.objects.count(), 0)
        self.assertTrue(i.ocorrencias.exists())
        self.assertTrue(Path(i.arquivos[0]["caminho"]).is_file())

    def test_atualiza_marca_ausente_e_nao_apaga(self):
        self.planilhas()
        self.importar()
        novas = [maquina("PC-EXP-07", "SER001", "AA:BB:CC:DD:EE:01", "Carlos Exemplo", memoria="32Gb")]
        r = self.importar([self.planilha("equip.xlsx", CABECALHO, novas)])
        pc = Equipamento.objects.get(hostname="PC-EXP-07")
        self.assertEqual(pc.memoria_gb, 32)
        self.assertEqual(pc.ip, "10.0.0.7")  # célula vazia não apaga
        self.assertEqual([p.matricula for p in pc.pessoas.all()], ["YAB00003"])
        self.assertEqual(Equipamento.objects.count(), 6)
        self.assertEqual(Equipamento.objects.filter(ativo=False).count(), 5)
        # Só a planilha de equipamentos foi enviada: colaboradores continuam ativos.
        self.assertFalse(Pessoa.objects.filter(matricula__isnull=False, ativo=False).exists())
        campos = [m["campo"] for a in r["alterados"] if a["nome"] == "PC-EXP-07" for m in a["mudancas"]]
        self.assertIn("usuários vinculados", campos)

    def test_desligado_continua_inativo_mesmo_usando_maquina(self):
        self.planilhas()
        self.importar()
        self.planilhas(colaboradores=COLABORADORES[1:])
        r = self.importar()
        joao = Pessoa.objects.get(matricula="YAB01134")
        self.assertFalse(joao.ativo)
        self.assertEqual(joao.equipamentos.count(), 1)
        self.assertEqual([a["ja_marcado"] for a in r["ausentes"]], [False])
        r = self.importar()
        self.assertEqual(r["contagem"]["pessoas"]["atualizados"], 0, r["alterados"])
        self.planilhas()
        self.importar()
        self.assertTrue(Pessoa.objects.get(pk=joao.pk).ativo)

    def test_reimportar_apos_confirmar_nao_muda_nada(self):
        self.planilhas()
        self.importar()
        reatribuir(ApelidoPessoa.objects.get(chave="ana.x"), Pessoa.objects.get(matricula="YAB00003"))
        r = self.importar()
        for contagem in r["contagem"].values():
            self.assertEqual((contagem["criados"], contagem["atualizados"]), (0, 0), r["alterados"])
        self.assertEqual(Pessoa.objects.get(matricula="YAB00003").email, "ana.x@yorozu.com.br")

    def test_erro_no_meio_nao_grava_nada(self):
        self.planilhas()
        i = importador.criar_importacao("cli", caminhos=importador.arquivos_da_pasta())
        importador.simular(i)
        with mock.patch.object(importador.Execucao, "marcar_ausentes", side_effect=RuntimeError("falhou")):
            with self.assertRaises(RuntimeError):
                importador.aplicar(i)
        self.assertEqual((Equipamento.objects.count(), Pessoa.objects.count()), (0, 0))
        i.refresh_from_db()
        self.assertEqual(i.status, "falhou")

    def test_confirmacao_exige_previa_atual(self):
        self.planilhas()
        i = importador.criar_importacao("cli", caminhos=importador.arquivos_da_pasta())
        importador.simular(i)
        Equipamento.objects.create(hostname="NB-02")
        with self.assertRaises(importador.PreviaDesatualizada):
            importador.aplicar(i)
        self.assertEqual(Equipamento.objects.count(), 1)

    def test_confirmacao_manual_persiste(self):
        self.planilhas()
        self.importar()
        apelido = ApelidoPessoa.objects.get(chave="pessoa desconhecida")
        provisoria = apelido.pessoa_id
        reatribuir(apelido, Pessoa.objects.get(matricula="YAB00003"))
        self.assertFalse(Pessoa.objects.filter(pk=provisoria).exists())
        self.importar()
        self.assertEqual(Equipamento.objects.get(hostname="NB-04").pessoas.get().matricula, "YAB00003")

    def test_csv(self):
        caminho = self.pasta / "dados" / "c.csv"
        caminho.write_text("Matrícula;Colaborador\nYAB00009;FULANO DE TAL\n", encoding="cp1252")
        self.importar()
        self.assertEqual(Pessoa.objects.get().nome, "Fulano de Tal")


class BuscaTest(Base):
    def setUp(self):
        super().setUp()
        self.planilhas()
        self.importar()

    def nomes(self, consulta, tipo):
        return [str(i["obj"]) for g in busca.buscar(consulta) if g["tipo"] == tipo for i in g["itens"]]

    def test_acento_caixa_parcial_e_erro(self):
        for consulta in ("joao", "JOÃO", "ficti", "joao ficticio", "ficticoi", "yab01134", "001134", "1134"):
            self.assertIn("João Pedro Fictício (YAB01134)", self.nomes(consulta, "pessoa"), consulta)

    def test_maquina_por_varios_campos(self):
        for consulta in ("pc-exp-07", "exp-0", "ser001", "aabbccddee01", "AA-BB-CC-DD-EE-01", "10.0.0.7",
                         "joao ficticio"):
            self.assertIn("PC-EXP-07", self.nomes(consulta, "equipamento"), consulta)

    def test_ir_direto(self):
        joao = Pessoa.objects.get(matricula="YAB01134")
        self.assertEqual(busca.destino_direto(busca.buscar("YAB01134")), joao.get_absolute_url())
        self.assertIsNone(busca.destino_direto(busca.buscar("VM-AP")))

    def test_edicao_manual_atualiza_indice(self):
        e = Equipamento.objects.get(hostname="NB-02")
        e.patrimonio = "PAT-9988"
        e.save()
        self.assertEqual(self.nomes("pat-9988", "equipamento"), ["NB-02"])
        e.delete()
        self.assertEqual(self.nomes("pat-9988", "equipamento"), [])
        Pessoa.objects.get(matricula="YAB01134").delete()
        self.assertEqual(self.nomes("yab01134", "pessoa"), [])


class TelasTest(Base):
    def test_exige_login(self):
        for url in ("/", "/buscar/?q=a", "/importar/", "/pendencias/"):
            self.assertEqual(self.client.get(url).status_code, 302, url)
        self.assertEqual(self.client.get("/saude/").status_code, 200)

    def test_consulta_so_visualiza(self):
        self.planilhas()
        self.importar()
        self.usuario(perfis.CONSULTA)
        pc = Equipamento.objects.get(hostname="PC-EXP-07")
        for url in ("/", "/?q=joao", "/buscar/?q=joao", pc.get_absolute_url(),
                    pc.pessoas.get().get_absolute_url(), pc.setor.get_absolute_url()):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for url in ("/importar/", "/pendencias/", "/nao-encontrados/", "/importacoes/1/arquivos/0/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(reverse("verificar", args=[pc.pk])).status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertNotContains(self.client.get("/"), "Importar / Atualizar dados")

    def test_administrador_importa_pela_tela(self):
        self.usuario(perfis.ADMINISTRADOR)
        self.assertContains(self.client.get("/"), "Importar / Atualizar dados")
        self.assertEqual(self.client.get("/admin/inventario/equipamento/add/").status_code, 200)
        caminho = self.planilhas()[1]
        envio = SimpleUploadedFile("equip.xlsx", caminho.read_bytes())
        resposta = self.client.post("/importar/", {"fonte": "upload", "arquivos": envio})
        i = Importacao.objects.get()
        self.assertRedirects(resposta, i.get_absolute_url())
        self.assertContains(self.client.get(i.get_absolute_url()), "Confirmar e gravar")
        self.assertEqual(Equipamento.objects.count(), 0)
        self.client.post(reverse("confirmar_importacao", args=[i.pk]), {"acao": "confirmar"})
        self.assertEqual(Equipamento.objects.count(), 6)
        self.assertEqual(self.client.get(reverse("baixar_arquivo", args=[i.pk, 0])).status_code, 200)
        for url in ("/importar/", "/pendencias/", "/nao-encontrados/", i.get_absolute_url()):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_arquivo_invalido(self):
        self.usuario(perfis.ADMINISTRADOR)
        resposta = self.client.post("/importar/", {"fonte": "upload",
                                    "arquivos": SimpleUploadedFile("x.xlsx", b"lixo")}, follow=True)
        self.assertContains(resposta, "Não foi possível ler")
        self.assertEqual(Importacao.objects.get().status, "falhou")

    def test_enter_vai_direto(self):
        self.planilhas()
        self.importar()
        self.usuario(perfis.CONSULTA)
        pc = Equipamento.objects.get(hostname="PC-EXP-07")
        self.assertRedirects(self.client.get("/?q=PC-EXP-07&ir=1"), pc.get_absolute_url())

    def test_decidir_ausentes(self):
        self.planilhas()
        self.importar()
        self.importar([self.planilha("equip.xlsx", CABECALHO, MAQUINAS[:1])])
        self.usuario(perfis.ADMINISTRADOR)
        a, b = Equipamento.objects.filter(ativo=False)[:2]
        self.client.post("/nao-encontrados/", {"acao": "excluir", "equipamento": [a.pk]})
        self.assertTrue(Equipamento.objects.filter(pk=a.pk).exists())  # sem confirmação
        self.client.post("/nao-encontrados/", {"acao": "excluir", "equipamento": [a.pk], "confirmo": "1"})
        self.client.post("/nao-encontrados/", {"acao": "manter", "equipamento": [b.pk]})
        self.assertFalse(Equipamento.objects.filter(pk=a.pk).exists())
        self.importar()
        self.assertTrue(Equipamento.objects.get(pk=b.pk).ativo)


class ListasECadastroTest(Base):
    def setUp(self):
        super().setUp()
        self.planilhas()
        self.importar()

    def test_listas_filtros_e_relatorios(self):
        self.usuario(perfis.CONSULTA)
        for url in ("/maquinas/", "/pessoas/", "/setores/", "/manutencoes/", "/relatorios/",
                    "/maquinas/?ordem=-setor&rede=sem&memoria=16&ativo=todos", "/maquinas/?marca=-&pagina=99",
                    "/manutencoes/?de=2026-01-01&ate=lixo", "/pessoas/?maquinas=sem&matricula=com"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        for chave in ("em_uso_sem_usuario", "disponivel_com_usuario", "repetidos", "sem_serie", "ip_divergente"):
            self.assertEqual(self.client.get(f"/maquinas/?problema={chave}").status_code, 200, chave)
        pagina = self.client.get("/maquinas/?q=joao").context["pagina"]
        self.assertEqual([e.hostname for e in pagina], ["PC-EXP-07"])

    def test_exporta_excel_filtrado(self):
        from io import BytesIO

        self.usuario(perfis.CONSULTA)
        Equipamento.objects.filter(hostname="NB-02").update(observacoes="=1+1")
        resposta = self.client.get("/maquinas/?q=nb-02&exportar=1")
        ws = openpyxl.load_workbook(BytesIO(resposta.content)).active
        self.assertEqual(ws.max_row, 2)
        celula = ws.cell(2, [c.value for c in ws[1]].index("Observações") + 1)
        self.assertEqual((celula.value, celula.data_type), ("=1+1", "s"))
        for url in ("/pessoas/?exportar=1", "/setores/?exportar=1", "/manutencoes/?exportar=1",
                    "/relatorios/?exportar=1"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_consulta_nao_cadastra(self):
        self.usuario(perfis.CONSULTA)
        pc = Equipamento.objects.get(hostname="PC-EXP-07")
        for url in ("/maquinas/novo/", "/pessoas/novo/", "/setores/novo/", "/manutencoes/novo/",
                    f"/maquinas/{pc.pk}/editar/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
            self.assertEqual(self.client.post(url, {}).status_code, 403, url)

    def test_cadastra_e_edita(self):
        self.usuario(perfis.ADMINISTRADOR)
        carlos = Pessoa.objects.get(matricula="YAB00003")
        dados = {"hostname": "nb-novo", "mac": "aabbccddee99", "numero_serie": "abc9", "ativo": "on",
                 "usuarios": [carlos.pk]}
        self.client.post("/maquinas/novo/", dados)
        nova = Equipamento.objects.get(hostname="NB-NOVO")
        self.assertEqual((nova.mac, nova.numero_serie, nova.origem), ("AA:BB:CC:DD:EE:99", "ABC9", "manual"))
        self.assertEqual(list(nova.pessoas.all()), [carlos])
        self.assertContains(self.client.post("/maquinas/novo/", dados), "Já existe uma máquina")
        self.assertContains(self.client.post("/maquinas/novo/", {"hostname": "x", "mac": "zz"}), "MAC inválido")
        self.client.post(f"/maquinas/{nova.pk}/editar/", {"hostname": "NB-NOVO", "ativo": "on"})
        self.assertEqual(nova.pessoas.count(), 0)
        self.client.post("/pessoas/novo/", {"nome": "Nova Pessoa", "matricula": "yab007", "tipo": "pessoa", "ativo": "on"})
        self.assertTrue(Pessoa.objects.filter(matricula="YAB00007").exists())
        self.assertContains(self.client.post("/setores/novo/", {"nome": "logistica"}), "Já existe um setor")
        self.client.post("/manutencoes/novo/", {"equipamento": nova.pk, "data": "2026-12-01T10:00", "tipo": "Corretiva"})
        self.assertEqual(nova.manutencoes.count(), 1)
        pc = Equipamento.objects.get(hostname="PC-EXP-07")
        for url in (f"/maquinas/{pc.pk}/editar/", f"/pessoas/{carlos.pk}/editar/",
                    f"/setores/{pc.setor_id}/editar/", f"/manutencoes/{pc.manutencoes.get().pk}/editar/",
                    "/manutencoes/novo/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        # Cadastro manual sobrevive à reimportação.
        self.importar()
        self.assertTrue(Equipamento.objects.get(pk=nova.pk).ativo)

    def test_editar_sem_mudar_preserva_vinculo_da_planilha(self):
        self.usuario(perfis.ADMINISTRADOR)
        pc = Equipamento.objects.get(hostname="PC-EXP-07")
        antes = pc.vinculos.get()
        self.client.post(f"/maquinas/{pc.pk}/editar/", {
            "hostname": pc.hostname, "numero_serie": pc.numero_serie, "mac": pc.mac, "ativo": "on",
            "usuarios": [antes.pessoa_id]})
        depois = pc.vinculos.get()
        self.assertEqual((depois.pk, depois.origem), (antes.pk, "planilha"))


class MonitorTest(TestCase):
    def verificar(self, maquina_, dns, respostas):
        async def resolver(nome):
            return dns

        async def testar(ip):
            return respostas.get(ip, "")

        with mock.patch.object(monitoramento, "resolver", resolver), \
                mock.patch.object(monitoramento, "testar", testar):
            monitoramento.verificar([maquina_])
        return StatusRede.objects.get(equipamento=maquina_)

    def test_online_divergente_e_historico(self):
        e = Equipamento.objects.create(hostname="PC1", ip="10.0.0.1")
        s = self.verificar(e, ["10.0.0.2"], {"10.0.0.2": "porta 445"})
        self.assertEqual((s.online, s.metodo, s.ip_divergente, s.ip_resolvido), (True, "porta 445", True, "10.0.0.2"))
        visto = s.ultima_online
        s = self.verificar(e, ["10.0.0.1"], {})
        self.assertEqual((s.online, s.ip_divergente, s.ultima_online), (False, False, visto))
        self.assertEqual(EventoStatus.objects.count(), 2)

    def test_nome_repetido_sem_ip_nao_e_verificado(self):
        e = Equipamento.objects.create(hostname="VM-AP")
        Equipamento.objects.create(hostname="VM-AP")
        s = self.verificar(e, ["10.0.0.9"], {"10.0.0.9": "ping"})
        self.assertIsNone(s.online)
        self.assertIn("repetido", s.detalhe)


class HistoricoUsoTest(Base):
    """Histórico de quem usou cada máquina, mantido a partir dos vínculos."""

    def setUp(self):
        super().setUp()
        self.pc = Equipamento.objects.create(hostname="PC-HIST")
        self.ana = Pessoa.objects.create(nome="Ana Fictícia", matricula="YAB09001")
        self.bia = Pessoa.objects.create(nome="Bia Fictícia", matricula="YAB09002")

    def test_vincular_e_desvincular_abre_e_fecha_periodo(self):
        v = Vinculo.objects.create(equipamento=self.pc, pessoa=self.ana)
        h = HistoricoUso.objects.get()
        self.assertEqual((h.pessoa, h.pessoa_nome, h.fim, h.origem), (self.ana, "Ana Fictícia", None, "manual"))
        v.delete()
        h.refresh_from_db()
        self.assertIsNotNone(h.fim)
        Vinculo.objects.create(equipamento=self.pc, pessoa=self.ana)  # voltou a usar: novo período
        self.assertEqual(HistoricoUso.objects.filter(pessoa=self.ana).count(), 2)

    def test_troca_de_pessoa_no_mesmo_vinculo(self):
        v = Vinculo.objects.create(equipamento=self.pc, pessoa=self.ana)
        v.pessoa = self.bia
        v.save()
        self.assertIsNotNone(HistoricoUso.objects.get(pessoa=self.ana).fim)
        self.assertIsNone(HistoricoUso.objects.get(pessoa=self.bia).fim)

    def test_edicao_pela_tela_registra_quem_alterou(self):
        admin = self.usuario("Administrador")
        dados = {"hostname": "PC-HIST", "usuarios": [self.ana.pk, self.bia.pk], "ativo": "on"}
        self.client.post(reverse("editar_maquinas", args=[self.pc.pk]), dados)
        self.assertEqual(set(HistoricoUso.objects.filter(fim=None).values_list("usuario", flat=True)), {admin.pk})
        self.client.post(reverse("editar_maquinas", args=[self.pc.pk]), dict(dados, usuarios=[self.bia.pk]))
        self.assertIsNotNone(HistoricoUso.objects.get(pessoa=self.ana).fim)
        pagina = self.client.get(reverse("equipamento", args=[self.pc.pk]))
        self.assertContains(pagina, "Histórico de usuários")
        self.assertContains(pagina, "Ana Fictícia")
        self.assertContains(self.client.get(reverse("pessoa", args=[self.ana.pk])), "PC-HIST")

    def test_pessoa_excluida_mantem_nome_no_historico(self):
        Vinculo.objects.create(equipamento=self.pc, pessoa=self.ana)
        self.ana.delete()
        h = HistoricoUso.objects.get()
        self.assertEqual((h.pessoa, h.pessoa_nome), (None, "Ana Fictícia"))
        self.assertIsNotNone(h.fim)

    def test_importacao_registra_origem_e_previa_nao_grava(self):
        self.planilhas()
        i = importador.criar_importacao("cli", caminhos=importador.arquivos_da_pasta())
        importador.simular(i)
        self.assertFalse(HistoricoUso.objects.filter(equipamento__hostname="PC-EXP-07").exists())
        importador.aplicar(i)
        h = HistoricoUso.objects.get(equipamento__hostname="PC-EXP-07")
        self.assertEqual((h.origem, h.importacao_id, h.fim), ("planilha", i.pk, None))
        self.importar()  # reimportar igual não mexe no histórico
        self.assertEqual(HistoricoUso.objects.filter(equipamento__hostname="PC-EXP-07").count(), 1)
        maquinas = [list(m) for m in MAQUINAS]
        maquinas[0][9], maquinas[0][10] = "Maria Teste da Silva", "maria.s@yab.com.br"
        self.planilhas(maquinas=maquinas)
        self.importar()
        historico = HistoricoUso.objects.filter(equipamento__hostname="PC-EXP-07")
        self.assertEqual(historico.filter(fim=None).get().pessoa.matricula, "YAB00002")
        self.assertEqual(historico.exclude(fim=None).get().pessoa.matricula, "YAB01134")

    def test_migracao_abre_vinculos_existentes(self):
        from importlib import import_module

        from django.apps import apps as registro

        Vinculo.objects.create(equipamento=self.pc, pessoa=self.ana)
        HistoricoUso.objects.all().delete()
        import_module("inventario.migrations.0003_historico_uso").abrir_vinculos_atuais(registro, None)
        h = HistoricoUso.objects.get()
        self.assertTrue(h.inicio_desconhecido)
        self.assertIsNone(h.fim)
