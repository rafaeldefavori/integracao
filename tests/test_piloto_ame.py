import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from integracao import piloto_ame as piloto


class PilotoTests(unittest.TestCase):
    def test_rotas_de_consulta(self):
        with TestClient(piloto.app) as client, patch.object(piloto, "leitura") as leitura:
            self.assertEqual(client.get("/pedidos?origem=1").status_code, 401)
            self.assertEqual(client.get("/pedidos?origem=4").status_code, 404)
            self.assertEqual(client.post("/pedidos?origem=1").status_code, 405)
            self.assertEqual(client.post("/api/reservas").status_code, 404)
            leitura.assert_not_called()

    def test_sessao_e_supervisao(self):
        c = MagicMock()

        @contextmanager
        def leitura():
            yield c

        with TestClient(piloto.app, base_url="https://teste") as client, patch.object(piloto, "leitura", leitura):
            client.cookies.set("__Host-cassetes-session", "a"*43)
            c.execute.return_value.fetchone.side_effect = [None, ("teste", 0), ("teste", 1), (10, 8)]
            self.assertEqual(client.get("/pedidos?origem=2").status_code, 401)
            self.assertEqual(client.get("/pedidos?origem=2").status_code, 403)
            c.execute.return_value.fetchall.return_value = []
            response = client.get("/pedidos?origem=2&busca=123")
            self.assertEqual(response.json(), dict(total=10, comExame=8, items=[], proxima=False))
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(c.execute.call_args.args[1:], (2, "123", "123", 1, 41))
