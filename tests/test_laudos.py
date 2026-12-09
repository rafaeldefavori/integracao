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

    def test_salutem_payload_prepared_for_simulation(self):
        self.assertEqual(laudos.envelope(10,20,b"%PDF-1.4"),
            {"itemPedidoExameId":"10","pacienteId":"20","crm":"","arquivo":"JVBERi0xLjQ="})

    def test_unimed_receipt_contract(self):
        import json
        cases = [(200, {"status":200, "active":"File received successfully.", "path":"/receive-iap-pdf"}, "ENVIADO"),
                 (200, {}, "A_CONFIRMAR"), (422, {}, "FALHA"), (503, {}, "A_CONFIRMAR")]
        client = httpx.Client
        for code, body, expected in cases:
            def reply(request):
                self.assertEqual(str(request.url), laudos.UNIMED_URL)
                self.assertEqual(request.headers["Authorization"], "teste")
                self.assertEqual(request.headers["X-UNIMED-VERSION"], "1.0.0.0.0")
                self.assertEqual(json.loads(request.content), {"codigo":"2","codigoPai":"99","pdfBase64":"JVBERi0xLjQ="})
                return httpx.Response(code, json=body)
            with self.subTest(code=code, expected=expected), patch.object(
                laudos.httpx, "Client", side_effect=lambda **kw:client(transport=httpx.MockTransport(reply), **kw)):
                state, status, _ = laudos.post_unimed(laudos.UNIMED_URL, "teste", 99, 2, b"%PDF-1.4")
                self.assertEqual((state, status), (expected, code))

    def test_unimed_configuration_reports_the_field(self):
        with patch.dict(os.environ, UNIMED_AUTHORIZATION="teste"):
            for value in (None, "   ", laudos.UNIMED_URL, laudos.UNIMED_URL + "/"):
                self.assertEqual(laudos.unimed_destination(value), (laudos.UNIMED_URL, "teste"))
            with self.assertRaises(HTTPException) as error:
                laudos.unimed_destination("https://outra.invalid/")
            self.assertIn("ENDPOINT_DEVOLUCAO", error.exception.detail)
        for value, reason in [("", "ausente"), ("abc\ndef", "inválidos")]:
            with patch.dict(os.environ, UNIMED_AUTHORIZATION=value), self.assertRaises(HTTPException) as error:
                laudos.unimed_destination(None)
            self.assertIn(reason, error.exception.detail)
