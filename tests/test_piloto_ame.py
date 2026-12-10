import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from integracao import piloto_ame as piloto
from integracao import piloto_sessao as sessao


class PilotoTests(unittest.TestCase):
    def setUp(self):
        self.origem = "https://teste:7444"
        self.headers = {"Origin": self.origem}
        self.dados = {"user": "operador", "password": "correta"}
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(sessao, "ARQUIVO", str(Path(tmp) / "acesso.db")))
        self.enterContext(patch.dict(os.environ, PUBLIC_ORIGIN=self.origem))
        self.c = MagicMock()
        self.leitura = self.enterContext(patch.object(piloto, "leitura"))
        self.leitura.return_value.__enter__.return_value = self.c
        proxy = FastAPI(lifespan=piloto.lifespan)
        proxy.mount("/integracao", piloto.app)
        self.client = self.enterContext(TestClient(proxy, base_url=self.origem))

    def login(self, *rows):
        self.c.execute.return_value.fetchone.side_effect = rows
        return self.client.post("/integracao/login", json=self.dados, headers=self.headers)

    def pedidos(self):
        return self.client.get("/integracao/pedidos?origem=2&busca=123")

    def test_outros_portais_e_rotas_de_escrita(self):
        self.client.cookies.set("__Host-cassetes-session", "a" * 43)
        self.client.cookies.set("__Host-integracao", "a" * 64)
        self.assertEqual(self.pedidos().status_code, 401)
        self.assertEqual(self.client.post("/integracao/login", json=self.dados, headers={"Origin": "https://teste:7443"}).status_code, 403)
        self.assertEqual(self.client.post("/integracao/pedidos?origem=1").status_code, 405)
        self.assertEqual(self.client.post("/integracao/api/reservas").status_code, 404)
        self.leitura.assert_not_called()

    def test_credencial_e_permissao(self):
        self.assertEqual(self.login(None).status_code, 401)
        self.assertEqual(self.login(("operador", "diferente", 0)).status_code, 401)
        self.assertEqual(self.login(("operador", "correta", 1)).status_code, 403)
        self.assertEqual(self.login(("operador", "correta", 0), None).status_code, 403)
        self.assertEqual(self.pedidos().status_code, 401)

    def test_consulta_com_permissao_normal_e_logout(self):
        direitos = (0, 0, 0, 0)  # p_integracao=1, apenas leitura
        r = self.login(("operador", "correta", 0), direitos)
        self.assertEqual(r.status_code, 200)
        for flag in ("HttpOnly", "Secure", "Path=/integracao/", "SameSite=strict"):
            self.assertIn(flag, r.headers["set-cookie"])
        token = self.client.cookies.get(sessao.COOKIE)
        self.c.execute.return_value.fetchone.side_effect = [direitos, (10, 8)]
        self.c.execute.return_value.fetchall.return_value = []
        r = self.pedidos()
        self.assertEqual(r.json(), dict(total=10, comExame=8, items=[], proxima=False))
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.c.execute.call_args.args[1:], (2, "123", "123", 1, 41))
        self.c.execute.return_value.fetchone.side_effect = [None]
        self.assertEqual(self.pedidos().status_code, 403)
        self.assertEqual(self.client.post("/integracao/logout", headers={"Origin": "https://teste:7443"}).status_code, 403)
        self.assertEqual(sessao.identificar(token), "operador")
        self.assertEqual(self.client.post("/integracao/logout", headers=self.headers).status_code, 200)
        self.assertIsNone(sessao.identificar(token))
        self.assertEqual(self.pedidos().status_code, 401)

    def test_expiracao_e_rodizio(self):
        with patch.object(sessao.time, "time", return_value=100):
            token = sessao.iniciar("operador", "", "ip")
            novo = sessao.iniciar("operador", token, "ip")
            self.assertIsNone(sessao.identificar(token))
            self.assertEqual(sessao.identificar(novo), "operador")
        with patch.object(sessao.time, "time", return_value=100 + sessao.DURACAO):
            self.assertIsNone(sessao.identificar(novo))

    def test_limite_de_tentativas(self):
        self.c.execute.return_value.fetchone.return_value = None
        for _ in range(30):
            self.assertEqual(self.client.post("/integracao/login", json=self.dados, headers=self.headers).status_code, 401)
        self.assertEqual(self.client.post("/integracao/login", json=self.dados, headers=self.headers).status_code, 429)
        self.assertEqual(self.leitura.call_count, 30)
