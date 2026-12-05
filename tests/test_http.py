import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from integracao import main


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app, base_url="https://homolog.test")

    def test_public_page_and_protected_actions(self):
        self.assertEqual(self.client.get("/").status_code,200)
        for path in ("contexto","pedidos?origem=1","pacientes?origem=1&item=1&busca=teste"):
            self.assertEqual(self.client.get("/api/"+path).status_code,401)
        self.assertEqual(self.client.post("/api/desassociar",json={}).status_code,401)

    def test_only_the_simulation_route_is_available(self):
        self.assertEqual(self.client.post("/api/laudos/enviar",json={}).status_code,404)
        self.assertEqual(self.client.post("/api/laudos/simular",json={}).status_code,401)
        import pydantic
        binding=dict(origem=7,item=31,exame="B2600031")
        for options in [{},{"cenario":"real"},{"cenario":"positivo","destino":"https://ame.invalid"}]:
            with self.assertRaises(pydantic.ValidationError):
                main.SimulateReport(**binding,**options)

    @patch.dict(os.environ, PUBLIC_ORIGIN="https://homolog.test")
    @patch.object(main,"iap_get")
    def test_foreign_origin_and_expired_password(self, identity):
        self.client.cookies.set("__Host-iap-session","ficticio")
        self.assertEqual(self.client.post("/api/desassociar", headers={"Origin":"https://outro.test"},json={}).status_code,403)
        identity.assert_not_called()
        identity.return_value={"authenticated":True,"id":"teste","mustChangePassword":True}
        self.assertEqual(self.client.get("/api/contexto").status_code,403)

    def test_reject_repeated_item_or_empty_reason(self):
        import pydantic
        with self.assertRaises(pydantic.ValidationError):
            main.Reserve(origem=1,itens=[11,11],unidade=2,tipo=3)
        with self.assertRaises(pydantic.ValidationError):
            main.Unlink(origem=1,item=11,exame="B2600011",motivo="  ")
