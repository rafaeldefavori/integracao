import unittest
from datetime import datetime
from unittest.mock import patch
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import httpx
from fastapi import HTTPException

from integracao import tasy


def soap(inner):
    return (f'<s:Envelope xmlns:s="{tasy.SOAP}"><s:Body>'
            f'<w:obterListaExamesPendentesResponse xmlns:w="{tasy.WHEB}"><w:out>{inner}</w:out>'
            '</w:obterListaExamesPendentesResponse></s:Body></s:Envelope>').encode()


def fixture():
    fields='<NR_PRESCRICAO>5500</NR_PRESCRICAO><NM_PACIENTE>Paciente Fictício</NM_PACIENTE>'
    date='<DT_PRESCRICAO>05/12/2026 14:35:59</DT_PRESCRICAO>'
    rows=''.join(f'<EXAME>{fields}{date}<NR_SEQUENCIA>{seq}</NR_SEQUENCIA></EXAME>' for seq in (1,2,2))
    return '<LABORATORIO><EXAMES>'+rows+'</EXAMES></LABORATORIO>'


class TestTasy(unittest.TestCase):
    def test_pending_operation_and_encodings(self):
        def remote(request):
            self.assertEqual(request.method,'POST')
            op=ET.fromstring(request.content).find(f'{{{tasy.SOAP}}}Body')[0]
            self.assertEqual(op.tag,f'{{{tasy.WHEB}}}obterListaExamesPendentes')
            self.assertEqual([e.text for e in op],['web','a<&','tasyuser'])
            return httpx.Response(200,content=soap(escape(fixture())))
        with httpx.Client(transport=httpx.MockTransport(remote)) as client,patch.object(httpx,'stream',client.stream):
            rows=tasy.read_pending(('https://soap.invalid/service','web','a<&','tasyuser'))
        self.assertEqual(list(rows),[(5500,1),(5500,2)])
        fields=dict(zip(tasy.FIELDS,rows[5500,2][0]))
        self.assertEqual(fields['DT_PRESCRICAO'],datetime(2026,12,5,14,35,59))
        self.assertIsNone(fields['DT_COLETA'])
        for inner in (fixture(),'<![CDATA['+fixture()+']]>'):
            self.assertEqual(tasy.parse_response(soap(inner)),rows)

    def test_empty_fault_and_inconsistent_items(self):
        self.assertEqual(tasy.parse_response(soap('<LABORATORIO><EXAMES/></LABORATORIO>')),{})
        for raw in (soap(''),soap('<ERRO/>'),soap(escape('<!DOCTYPE x><LABORATORIO><EXAMES/></LABORATORIO>')),
                    f'<s:Envelope xmlns:s="{tasy.SOAP}"><s:Body><s:Fault/></s:Body></s:Envelope>'.encode(),
                    soap(escape(fixture().replace('05/12/2026','99/00/2026')))):
            with self.assertRaises(HTTPException) as err:
                tasy.parse_response(raw)
            self.assertEqual(err.exception.status_code,502)
        with self.assertRaises(HTTPException) as err:
            tasy.parse_response(soap(escape(fixture().replace('<NR_SEQUENCIA>2','<DS_OBSERVACAO>A</DS_OBSERVACAO><NR_SEQUENCIA>2',1))))
        self.assertEqual(err.exception.status_code,409)
