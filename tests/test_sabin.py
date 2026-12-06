import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from integracao import sabin, sabin_simulador as sim


class GatewayTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        token = directory/'token'
        token.write_text('ficticio')
        self.enterContext(patch.dict(os.environ,SABIN_TOKEN_FILE=str(token),SABIN_SIM_DB=str(directory/'sim.sqlite')))
        self.client = self.enterContext(TestClient(sim.app, headers={'Authorization':'Bearer ficticio'}))
        self.path = sim.PREFIX

    def get(self,**filters):
        return self.client.get(self.path+'/pedidos-pendentes',params=filters).json()['dados']

    def sync(self, order, *items, status='SINCRONIZADO'):
        return self.client.post(self.path+'/exames-sincronizados',json=dict(sabin.fields(order),exames=[
            dict(sabin.item_fields(e),dataSincronizacao='2026-08-31 10:15:00',statusSincronizacao=status) for e in items]))

    def test_auth_paging_and_filters(self):
        for route in ('/pedidos-pendentes','/exames-sincronizados','/laudos'):
            for headers in ({'Authorization':''},{'Authorization':'Bearer incorreto'}):
                res = self.client.request('GET' if route.startswith('/pedidos') else 'POST',self.path+route,headers=headers,json={})
                self.assertEqual(res.status_code,401)
                self.assertFalse(res.json()['sucesso'])
        self.assertEqual(self.get()['totalRegistros'],2)
        self.assertNotEqual(self.get(limite=1)['pedidos'],self.get(pagina=2,limite=1)['pedidos'])
        self.assertEqual(self.get(pagina=3,limite=1)['pedidos'],[])
        orders = self.get(modalidade='CITO')['pedidos']
        self.assertEqual(len(orders),1)
        self.assertEqual([e['siglaModalidade'] for e in orders[0]['exames']],['CITO'])
        self.assertEqual(self.get(dataInicial='2099-01-01')['totalRegistros'],0)
        self.assertEqual(self.get(dataFinal='1999-01-01')['totalRegistros'],0)
        self.assertEqual(self.client.get(self.path+'/pedidos-pendentes?pagina=0').status_code,400)
        self.assertEqual(self.client.post('/_simulador/lotes').status_code,201)
        self.assertEqual(self.get()['totalRegistros'],4)

    def test_sync_atomic_and_report_replay(self):
        order,other = self.get()['pedidos']
        a,b = order['exames']
        report = sabin.sample_report(order,a)
        def send(**changes):
            return self.client.post(self.path+'/laudos',json=dict(report,**changes))
        self.assertEqual(send().status_code,409)
        self.assertEqual(self.sync(order,a,dict(b,accessionNumber='outro')).status_code,422)
        self.assertEqual(self.sync(order,other['exames'][0]).status_code,422)
        self.assertEqual(self.sync(order,a,a).status_code,409)
        self.assertEqual(self.sync(dict(order,codigoPedido=99),a).status_code,404)
        self.assertEqual(len(self.get()['pedidos'][0]['exames']),2)
        self.assertEqual(self.sync(order,b,status='ERRO').status_code,200)
        self.assertEqual(self.sync(order,a).json()['dados']['examesProcessados'],1)
        self.assertEqual(self.sync(order,a).status_code,200)
        self.assertEqual(len(self.get()['pedidos'][0]['exames']),1)
        self.assertEqual(send(accessionNumber='outro').status_code,422)
        self.assertEqual(send(codigoPaciente=1).status_code,422)
        self.assertEqual(send(laudo=dict(tipo='PDF_BASE64',conteudoBase64='?')).status_code,422)
        self.assertEqual(send(operacao='A').status_code,409)
        self.assertEqual(send().json()['dados']['status'],'LAUDO_RECEBIDO')
        self.assertEqual(send().status_code,200)
        self.assertEqual(send(codigoLaudo='OUTRO').status_code,409)
        self.assertEqual(send(operacao='A').status_code,200)
        self.assertEqual(send(operacao='E').status_code,422)
        self.assertEqual(self.sync(order,b,status='REJEITADO').status_code,200)
        self.assertEqual(self.get()['totalRegistros'],1)

    def test_field_errors_stay_inside_contract(self):
        res=self.client.post(self.path+'/laudos',json={})
        self.assertEqual(res.status_code,400)
        self.assertIn('codigoLaudo',[e['campo'] for e in res.json()['erros']])
        with self.assertRaises(HTTPException) as fail:
            sabin.call(self.client,'POST',self.path+'/laudos',json={})
        self.assertEqual(fail.exception.status_code,400)
