"""Testes do índice, da busca e das telas, com dados fictícios. Rodar: python -m unittest discover testes"""
import unittest

from inventario_rapido import telas, windows
from inventario_rapido.dados import Indice, normalizar, trechos


def tabela(campos, linhas):
    return {"campos": campos, "linhas": linhas}


PESSOA = ["id", "nome", "matricula", "login", "email", "cargo", "setor", "generica", "ativo",
          "matricula_planilha", "observacoes", "apelidos"]
MAQUINA = ["id", "hostname", "patrimonio", "tipo", "marca", "modelo", "numero_serie", "mac", "memoria_gb",
           "propriedade", "situacao", "setor", "ip", "observacoes", "data_aquisicao", "usuario_planilha", "ativo"]
STATUS = ["id", "online", "metodo", "ultima_verificacao", "ultima_online", "ip_resolvido", "ip_divergente", "detalhe"]

BRUTO = {
    "versao": 1,
    "setores": tabela(["id", "nome"], [[1, "Logística"], [2, "TI"]]),
    "pessoas": tabela(PESSOA, [
        [10, "João Pedro Fictício", "YAB001134", "joao.p", "joao.p@exemplo.com", "Analista", 1, False, True, "",
         "", ["Joao P."]],
        [11, "Maria Teste da Silva", "YAB00002", "", "", "", 2, False, True, "", "", []],
        [12, "Portaria", None, "", "", "", None, True, True, "", "", []],
    ]),
    "maquinas": tabela(MAQUINA, [
        [20, "PC-EXP-07", "P-100", "Notebook", "Dell", "Latitude", "SER001", "AA:BB:CC:DD:EE:01", 16, "Empresa",
         "Em uso", 1, "10.0.0.7", "", "2024-01-02", "João Pedro", True],
        [21, "NB-02", "", "Notebook", "Lenovo", "V15", "SER002", "", 8, "", "", 2, None, "", None, "", False],
    ]),
    "vinculos": tabela(["maquina", "pessoa"], [[20, 10], [21, 10], [21, 11]]),
    "manutencoes": tabela(["id", "maquina", "data", "categoria", "tipo", "descricao"],
                          [[30, 20, "2026-01-23T10:00:00-03:00", "Hardware", "Preventiva", "Limpeza interna"]]),
}
STATUS_BRUTO = {"status": tabela(STATUS, [[20, True, "ping", "2026-12-11T09:00:00-03:00", None, "10.0.0.70", True, ""],
                                          [21, False, "", "2026-12-11T09:00:00-03:00", None, None, False, ""]])}


class BuscaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.indice = Indice(BRUTO, STATUS_BRUTO)

    def ids(self, consulta, tipo):
        return [r.registro.id for t, _, rs in self.indice.buscar(consulta) if t == tipo for r in rs]

    def test_acento_caixa_e_parcial(self):
        self.assertEqual(self.ids("joao", "pessoa"), [10])
        self.assertEqual(self.ids("JOÃO PED", "pessoa"), [10])
        self.assertEqual(self.ids("silv", "pessoa"), [11])

    def test_erro_de_digitacao(self):
        self.assertIn(10, self.ids("jaoo", "pessoa"))
        self.assertIn(11, self.ids("mraia", "pessoa"))

    def test_campos_da_maquina(self):
        for consulta in ("PC-EXP", "P-100", "SER001", "aabbccddee01", "10.0.0.7", "10.0.0.70", "latitude"):
            self.assertEqual(self.ids(consulta, "maquina")[:1], [20], consulta)

    def test_matricula_sem_zeros(self):
        self.assertEqual(self.ids("1134", "pessoa"), [10])

    def test_todas_as_palavras_precisam_bater(self):
        self.assertEqual(self.ids("joao maria", "pessoa"), [])
        self.assertEqual(self.ids("notebook lenovo", "maquina"), [21])

    def test_pessoa_pela_maquina_e_setor(self):
        self.assertEqual(self.ids("logistica", "setor"), [1])
        self.assertIn(10, self.ids("NB-02", "pessoa"))

    def test_grupos_ordenados_pelo_melhor(self):
        grupos = self.indice.buscar("pc-exp-07")
        self.assertEqual(grupos[0][0], "maquina")

    def test_consulta_curta(self):
        self.assertEqual(self.indice.buscar("j"), [])


class TextoTest(unittest.TestCase):
    def test_normalizar(self):
        self.assertEqual(normalizar("João ÇÃO"), "joao cao")

    def test_trechos_no_texto_original(self):
        texto = "João Pedro"
        ini, fim = trechos(texto, ["joao"])[0]
        self.assertEqual(texto[ini:fim], "João")
        self.assertEqual(trechos("abab", ["ab"]), [(0, 4)])


class TelasTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.indice = Indice(BRUTO, STATUS_BRUTO)

    def test_resultado_mostra_campo_do_match(self):
        grupos = self.indice.buscar("10.0.0.7")
        linhas = telas.linhas_resultados(self.indice, grupos, ["10.0.0.7"])
        item = next(l for l in linhas if l.destino == ("maquina", 20))
        self.assertTrue(item.destaque_sub)
        self.assertEqual(item.ponto, "on")

    def test_detalhe_maquina_com_relacoes(self):
        titulo, selos, linhas, principal = telas.detalhe(self.indice, "maquina", 20)
        self.assertEqual((titulo, principal), ("PC-EXP-07", "PC-EXP-07"))
        destinos = [l.destino for l in linhas if l.destino]
        self.assertIn(("pessoa", 10), destinos)
        self.assertIn(("setor", 1), destinos)
        copiaveis = {l.titulo: l.copiar for l in linhas if l.copiar}
        self.assertEqual(copiaveis["IP cadastrado"], "10.0.0.7")
        self.assertTrue(any(l.tipo == "aviso" and "difere" in l.titulo for l in linhas))

    def test_detalhe_pessoa_e_setor(self):
        _, _, linhas, principal = telas.detalhe(self.indice, "pessoa", 10)
        self.assertEqual(principal, "YAB001134")
        self.assertEqual({l.destino for l in linhas if l.destino and l.destino[0] == "maquina"},
                         {("maquina", 20), ("maquina", 21)})
        _, _, linhas, _ = telas.detalhe(self.indice, "setor", 2)
        self.assertIn(("pessoa", 11), [l.destino for l in linhas])

    def test_inativa_marcada(self):
        _, selos, _, _ = telas.detalhe(self.indice, "maquina", 21)
        self.assertTrue(selos)


class AtalhoTest(unittest.TestCase):
    def test_interpretar(self):
        self.assertEqual(windows.interpretar_atalho("Ctrl+Alt+I"), (windows.MOD_CONTROL | windows.MOD_ALT, ord("I")))
        self.assertEqual(windows.interpretar_atalho("Ctrl+Shift+Space")[1], 0x20)
        self.assertEqual(windows.interpretar_atalho("Meta+F2"), (windows.MOD_WIN, 0x71))
        for invalido in ("I", "Ctrl+", "Ctrl+TeclaQueNaoExiste", "Hyper+I"):
            with self.assertRaises(ValueError):
                windows.interpretar_atalho(invalido)


if __name__ == "__main__":
    unittest.main()
