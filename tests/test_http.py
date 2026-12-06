import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

from integracao import main


class HttpTests(unittest.TestCase):
    def setUp(self):
        log=patch.object(main.auditoria,"iniciar",return_value=None);log.start();self.addCleanup(log.stop)
        self.client = TestClient(main.app, base_url="https://homolog.test")

    def test_public_page_and_protected_actions(self):
        self.assertEqual(self.client.get("/").status_code,200)
        for path in ("contexto","tasy/96/prescricoes","unimed/4/pedidos/1/completo","salutem/7/pedidos/1","agenda","agenda/execucoes/1/itens","importacoes/agenda","importacoes/execucoes/1/itens","pedidos?origem=1","pacientes?origem=1&item=1&busca=teste"):
            self.assertEqual(self.client.get("/api/"+path).status_code,401)
        self.assertEqual(self.client.post("/api/pedidos/cancelar",json={}).status_code,401)
        self.assertEqual(self.client.post("/api/desassociar",json={}).status_code,401)
        self.assertEqual(self.client.post("/api/agenda",json={}).status_code,401)
        self.assertEqual(self.client.post("/api/importacoes/7/executar",json={}).status_code,401)

    def test_cancel_requires_reason_and_distinct_items_with_expected_binding(self):
        from pydantic import ValidationError
        pedido={"item":"21","exame":None}
        for items, reason in (([], "Teste"), ([pedido],"   "), ([pedido,pedido],"Teste"), ([{"item":21}],"Teste")):
            with self.assertRaises(ValidationError):
                main.Cancelamento(origem=1,pedidos=items,motivo=reason)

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

    def test_schedule_accepts_only_local_scenarios_and_valid_times(self):
        import pydantic
        from datetime import datetime
        from integracao import agenda
        data=dict(horario="23:59",origens=[1,2],ativo=True,cenario="positivo")
        for change in ({"cenario":"real"},{"destino":"https://ame.invalid"},{"horario":"24:00"},
                       {"origens":[]},{"origens":[1,1]},{"id":1}):
            with self.assertRaises(pydantic.ValidationError):
                agenda.Schedule(**(data|change))
        self.assertEqual(agenda.next_time(datetime(2026,12,31,23,59),"23:59"),datetime(2027,1,1,23,59))
