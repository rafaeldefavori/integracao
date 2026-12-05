"""Navegação do operador com os serviços externos simulados."""
from playwright.sync_api import sync_playwright,expect
import os
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
def run():
 with sync_playwright() as p:
  browser=p.chromium.launch(executable_path=shutil.which('google-chrome') or os.getenv('CHROME_BIN'),args=['--no-sandbox'])
  page=browser.new_page(viewport={'width':1360,'height':850}, locale="pt-BR")
  errs=[];page.on('pageerror',lambda e:errs.append(str(e)))
  session={'logged':False,'exam':None,'confirmed':False,'entrada':None,'execucao':None,'events':[],'issued':False}
  def mock(r):
   req=r.request
   from urllib.parse import urlparse,parse_qs
   u=urlparse(req.url);path=u.path;q=parse_qs(u.query);body=req.post_data_json if req.method!='GET' else None
   if path=='/api/auth/me': data=dict(authenticated=session['logged'],name='Operador de teste')
   elif path=='/api/auth/csrf': data={'token':'ficticio'}
   elif path=='/api/auth/login': session['logged']=True;data={'authenticated':True}
   elif path=='/api/contexto': data={'usuario':'teste','unidades':[{'id':1,'nome':'Unidade A'},{'id':2,'nome':'Unidade B'}],'origens':[{'id':7,'nome':'Clínica Limeira','situacao':'salutem'},{'id':8,'nome':'Unidade histórica','situacao':'inativa'},{'id':9,'nome':'Outro sistema','situacao':'outro'}],'tipos':[{'id':3,'nome':'Anatomopatológico'}],'permissoes':{'operar':True,'cancelar':True,'ler':True}}
   elif path=='/api/integracoes/salutem/pedidos': data={'items':[{'id_item_pedido':'31','nm_paciente':'Paciente Fictício','dt_pedido':'2026-12-05','exame':'Biópsia'}]}
   elif path=='/api/integracoes/salutem/importar': session['issued']=True;data={'importados':1}
   elif path=='/api/pedidos':
    rows=[{'item':'31','paciente':'Paciente Fictício','data':'2026-12-05','procedimento':'Biópsia','conferido':session['confirmed'],'exame':session['exam'],'enviado':False,'statusEnvio':None,'noPaciente':1,'correspondencias':1,'entrada':session['entrada'],'execucao':session['execucao'],'reserva':1 if session['exam'] else None,'clinica':'Material de teste'}] if session['issued'] else []
    data={'items':rows,'proxima':False}
   elif path=='/api/integracoes/salutem/conferir': session['confirmed']=body['conferido'];data={}
   elif path=='/api/reservas': assert body['unidade']==1;session['exam']='B2600031';data=[{'exame':'B2600031','item':'31'}]
   elif path=='/api/unidade':
    assert body['anterior'] is None;session[body['etapa']]=body['unidade'];data={}
   elif path=='/api/desassociar':
    assert body['exame']=='B2600031' and body['motivo']=='Erro de vínculo';session['exam']=None;session['confirmed']=False;data={}
   else: return r.continue_()
   r.fulfill(json=data)
  page.route('**/api/**',mock)
  site=Path(__file__).resolve().parents[1]/'integracao'/'static'
  class Static(SimpleHTTPRequestHandler):
   def do_GET(self):
    self.path=self.path.replace('/assets/', '/')
    super().do_GET()
   def log_message(self,*args): pass
  http=ThreadingHTTPServer(('127.0.0.1',0),partial(Static,directory=str(site)))
  threading.Thread(target=http.serve_forever,daemon=True).start()
  page.goto('http://127.0.0.1:'+str(http.server_port)+'/')
  page.locator('#login-id').fill('teste');page.locator('#senha').fill('ficticia');page.get_by_role('button',name='Entrar',exact=True).click()
  page.select_option('#unidade','1')
  expect(page.locator('#origem option[value="9"]')).to_be_disabled()
  page.select_option('#origem','8')
  expect(page.locator('#aviso-origem')).to_contain_text('Origem inativa')
  expect(page.locator('#externo')).to_be_disabled()
  page.select_option('#origem','7')
  expect(page.locator('#aviso-origem')).to_be_hidden()
  page.locator('#aparencia summary').click();page.select_option('#tema','dark')
  expect(page.locator('html')).to_have_attribute('data-tema','dark')
  assert page.evaluate("localStorage.getItem('iap-theme')")=='dark'
  page.select_option('#densidade','compact')
  expect(page.locator('html')).to_have_attribute('data-densidade','compact')
  page.select_option('#tema','light');page.locator('#aparencia summary').click()
  page.set_viewport_size({'width':390,'height':840})
  expect(page.locator('#externo')).to_be_visible()
  overflow = page.evaluate("""() => ({
    width: innerWidth, document: document.documentElement.scrollWidth,
    outside: [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > innerWidth && !e.closest('table')).map(e => e.tagName + '.' + e.className)
  })""")
  assert overflow['document'] <= overflow['width'], overflow
  page.set_viewport_size({'width':1360,'height':850})
  page.get_by_role('button',name='Buscar no Salutem').click()
  page.get_by_role('checkbox',name='Selecionar pedido 31').check()
  page.locator('#lote').click();page.get_by_role('button',name='Confirmar importação').click()
  page.get_by_role('button',name='Abrir').click();page.get_by_role('button',name='Confirmar conferência').click()
  page.get_by_role('checkbox',name='Selecionar pedido 31').check()
  page.locator('#lote').click();page.get_by_role('button',name='Confirmar reserva').click()
  expect(page.locator('#mensagem')).to_contain_text('B2600031')
  page.select_option('#unidade','2');page.get_by_role('button',name='Abrir').click()
  page.get_by_role('button',name='Registrar entrada em Unidade B').click()
  assert session['entrada']==2
  page.get_by_role('button',name='Abrir').click()
  page.get_by_role('button',name='Emitir etiqueta').click()
  expect(page.get_by_text('Impressora / modelo')).to_be_visible()
  page.locator('#fechar').click()
  page.get_by_role('button',name='Abrir').click()
  page.get_by_role('button',name='Desassociar exame').click()
  page.get_by_role('button',name='Confirmar desassociação').click()
  expect(page.locator('#erro-dialogo')).to_contain_text('motivo')
  page.get_by_label('Motivo da desassociação').fill('Erro de vínculo')
  page.get_by_role('button',name='Confirmar desassociação').click()
  expect(page.locator('#mensagem')).to_contain_text('desassociado')
  assert session['exam'] is None and session['confirmed'] is False and not errs,errs
  browser.close();http.shutdown();http.server_close()
  print('OK · navegação em Chromium, sessão, importação, conferência, reserva, unidade, configurador de etiquetas e desassociação com motivo.')
run()
