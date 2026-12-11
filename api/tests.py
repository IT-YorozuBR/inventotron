"""Testes da API do app desktop, com dados fictícios."""
import gzip
import json

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from inventario import perfis
from inventario.models import Equipamento, Manutencao, Pessoa, Setor, StatusRede, Vinculo

from .models import TokenApi


class ApiTest(TestCase):
    def setUp(self):
        perfis.configurar()
        self.ti = Setor.objects.create(nome="TI")
        self.joao = Pessoa.objects.create(nome="João Fictício", matricula="YAB00001", setor=self.ti)
        self.pc = Equipamento.objects.create(hostname="PC-TESTE-01", ip="10.0.0.7", setor=self.ti,
                                             numero_serie="SER1", patrimonio="P-100")
        self.outro = Equipamento.objects.create(hostname="PC-TESTE-01", numero_serie="SER2")
        Vinculo.objects.create(equipamento=self.pc, pessoa=self.joao)
        Manutencao.objects.create(equipamento=self.pc, tipo="Preventiva", descricao="Limpeza")
        StatusRede.objects.create(equipamento=self.pc, online=True, metodo="ping")
        self.usuario = User.objects.create_user("consulta", password="senha-de-teste-123")
        self.usuario.groups.add(Group.objects.get(name=perfis.CONSULTA))
        _, self.token = TokenApi.criar(self.usuario, "teste")

    def get(self, nome, *args, token=None, **cabecalhos):
        token = self.token if token is None else token
        if token:
            cabecalhos["Authorization"] = f"Bearer {token}"
        return self.client.get(reverse(f"api:{nome}", args=args), headers=cabecalhos)

    def test_exige_token_valido(self):
        self.assertEqual(self.get("indice", token="").status_code, 401)
        self.assertEqual(self.get("indice", token="itk_errado").status_code, 401)
        TokenApi.objects.update(ativo=False)
        self.assertEqual(self.get("indice").status_code, 401)

    def test_sessao_do_site_nao_basta_e_nao_redireciona(self):
        self.client.force_login(self.usuario)
        resposta = self.client.get(reverse("api:indice"))
        self.assertEqual(resposta.status_code, 401)

    def test_usuario_sem_perfil_ou_inativo(self):
        sem_perfil = User.objects.create_user("x")
        _, token = TokenApi.criar(sem_perfil, "x")
        self.assertEqual(self.get("indice", token=token).status_code, 403)
        self.usuario.is_active = False
        self.usuario.save()
        self.assertEqual(self.get("indice").status_code, 401)

    def test_somente_leitura(self):
        resposta = self.client.post(reverse("api:indice"), headers={"Authorization": f"Bearer {self.token}"})
        self.assertEqual(resposta.status_code, 405)

    def test_token_guardado_so_como_hash(self):
        registro = TokenApi.objects.get()
        self.assertNotIn(self.token, (registro.hash, registro.inicio))
        self.get("eu")
        registro.refresh_from_db()
        self.assertIsNotNone(registro.ultimo_uso)

    def test_indice_enxuto_com_relacoes(self):
        dados = self.get("indice").json()
        pessoas = [dict(zip(dados["pessoas"]["campos"], linha)) for linha in dados["pessoas"]["linhas"]]
        maquinas = [dict(zip(dados["maquinas"]["campos"], linha)) for linha in dados["maquinas"]["linhas"]]
        self.assertEqual(pessoas[0]["nome"], "João Fictício")
        self.assertEqual(pessoas[0]["setor"], self.ti.pk)
        self.assertEqual(maquinas[0]["ip"], "10.0.0.7")
        self.assertEqual(dados["vinculos"]["linhas"], [[self.pc.pk, self.joao.pk]])
        self.assertEqual(dados["setores"]["linhas"], [[self.ti.pk, "TI"]])
        self.assertEqual(len(dados["manutencoes"]["linhas"]), 1)

    def test_etag_e_304(self):
        primeira = self.get("indice", **{"Accept-Encoding": "gzip"})
        etag = primeira["ETag"]
        self.assertEqual(self.get("indice", **{"If-None-Match": etag}).status_code, 304)
        Pessoa.objects.create(nome="Nova Pessoa")
        self.assertEqual(self.get("indice", **{"If-None-Match": etag}).status_code, 200)

    def test_resposta_comprimida(self):
        resposta = self.get("indice", **{"Accept-Encoding": "gzip"})
        self.assertEqual(resposta["Content-Encoding"], "gzip")
        self.assertIn("João", gzip.decompress(resposta.content).decode())

    def test_status(self):
        dados = self.get("status").json()
        linha = dict(zip(dados["status"]["campos"], dados["status"]["linhas"][0]))
        self.assertEqual((linha["id"], linha["online"]), (self.pc.pk, True))

    def test_detalhe_maquina(self):
        dados = self.get("maquina", self.pc.pk).json()
        self.assertEqual(dados["maquina"]["hostname"], "PC-TESTE-01")
        self.assertTrue(dados["status"]["online"])
        self.assertEqual(dados["homonimos"], [self.outro.pk])
        self.assertEqual(dados["historico_uso"][0]["pessoa"], self.joao.pk)
        self.assertEqual(self.get("maquina", 999999).status_code, 404)

    def test_detalhe_pessoa(self):
        dados = self.get("pessoa", self.joao.pk).json()
        self.assertEqual(dados["pessoa"]["matricula"], "YAB00001")
        self.assertEqual(dados["historico_uso"][0]["hostname"], "PC-TESTE-01")

    def test_comando_criar_token(self):
        from io import StringIO

        saida = StringIO()
        call_command("criar_token", "consulta", "--nome", "notebook", stdout=saida)
        token = saida.getvalue().strip().splitlines()[-1]
        self.assertEqual(self.get("eu", token=token).json()["usuario"], "consulta")

    def test_json_valido_sem_ascii_escapado(self):
        corpo = self.get("indice").content.decode()
        self.assertIn("João", corpo)
        json.loads(corpo)
