import os
import unittest
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from integracao import laudos


class ReportBackendTests(unittest.TestCase):
    def test_delphi_contract_and_exam_identity(self):
        seen=[]
        def handler(request):
            import json
            data=json.loads(request.content)
            seen.append(request.url.path)
            if request.url.path.endswith("/login"):
                self.assertEqual(data,{"login":"operador","senha":"teste"})
                return httpx.Response(200,json={"token":"teste-sessao"})
            self.assertEqual(request.headers["X-IAP-Token"],"teste-sessao")
            self.assertEqual((data["id_exame"],data["timbrado"],data["dados_faturamento"]),("B2600001","1"," "))
            self.assertIn("Prontuário 321",data["rodape"])
            return httpx.Response(200,json={"id_exame":"B2600001" if len(seen)==2 else "B2600002",
                "mime_type":"application/pdf","pdf_base64":"JVBERi0xLjQ="})
        client=httpx.Client
        with patch.dict(os.environ,MedicalPdf__BaseUrl="http://127.0.0.1:8088"),patch.object(
            laudos.httpx,"Client",side_effect=lambda **kw:client(transport=httpx.MockTransport(handler),**kw)):
            self.assertEqual(laudos.generate("operador","teste","B2600001",321),b"%PDF-1.4")
            with self.assertRaises(HTTPException):
                laudos.generate("operador","teste","B2600001",321)
        self.assertEqual(seen[:2],["/api/v1/auth/login","/api/v1/laudos/gerar-pdf"])

    def test_salutem_acceptance_is_exactly_http_200(self):
        import json
        payload=laudos.envelope(10,20,b"%PDF-1.4")
        client=httpx.Client
        for code,expected in [(200,"ENVIADO"),(202,"A_CONFIRMAR"),(422,"FALHA"),(503,"A_CONFIRMAR")]:
            def handler(request):
                self.assertTrue(request.headers["Authorization"].startswith("Basic "))
                self.assertEqual(json.loads(request.content),{"itemPedidoExameId":"10","pacienteId":"20","crm":"","arquivo":"JVBERi0xLjQ="})
                return httpx.Response(code)
            with patch.object(laudos.httpx,"Client",side_effect=lambda **kw:client(transport=httpx.MockTransport(handler),**kw)):
                self.assertEqual(laudos.deliver("https://ame.test/receber","teste","teste",payload)[:2],(expected,code))
