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
  def stripe_colors(rows):
   colors=rows.evaluate_all('(rows)=>rows.slice(0,3).map(r=>getComputedStyle(r).backgroundColor)')
   assert len(colors)==3 and colors[0]==colors[2] and colors[0]!=colors[1],colors
   return colors
  session={'logged':False,'exam':None,'confirmed':False,'entrada':None,'execucao':None,'events':[],'issued':False}
  list_reads=[]
  searches=[]
  def mock(r):
   req=r.request
   from urllib.parse import urlparse,parse_qs
   u=urlparse(req.url);path=u.path;q=parse_qs(u.query);body=req.post_data_json if req.method!='GET' else None
   if path=='/api/acesso/me': data=dict(authenticated=session['logged'],name='Operador de teste')
   elif path=='/api/auth/csrf': data={'token':'ficticio'}
   elif path=='/api/acesso/login': session['logged']=True;data={'authenticated':True}
   elif path=='/api/contexto': data={'usuario':'teste','unidades':[{'id':1,'nome':'Unidade A'},{'id':2,'nome':'Unidade B'}],'origens':[{'id':7,'nome':'Clínica Limeira','situacao':'salutem'},{'id':8,'nome':'Unidade histórica','situacao':'inativa'},{'id':9,'nome':'Outro sistema','situacao':'outro'},{'id':85,'nome':'Unimed Piracicaba','situacao':'unimed'},{'id':96,'nome':'Hospital Sepaco','situacao':'tasy'},{'id':97,'nome':'Hospital Albert Sabin','situacao':'sabin'}],'tipos':[{'id':3,'nome':'Anatomopatológico'}],'permissoes':{'operar':True,'cancelar':True,'agendar':True,'ler':True}}
   elif path=='/api/configuracoes':
    data={'etiqueta':session.get('label_style',{'simbolo':'datamatrix','fonte':None,'lado':None}),
          'origens':[{'id':n,'nome':name,**session.get('policy'+str(n),{'conferir':False,'cadastrar':False})}
                     for n,name in [(7,'Clínica Limeira'),(85,'Unimed Piracicaba')]]}
   elif path=='/api/configuracoes/etiqueta':
    assert body==dict(simbolo='qr',fonte=8,lado=7.5);session['label_style']=data=body
   elif path=='/api/configuracoes/pacientes/85':
    assert body==dict(conferir=False,cadastrar=True);session['policy85']=data=body
   elif path=='/api/pedidos' and q.get('origem')==['96']:
    base=dict(paciente='Paciente Tasy Fictício',pedido='5500',codigo='1',codigoPai='4',sequenciaId='4',conferido=True,vinculo=13,noPaciente=13,correspondencias=1,totalExames=2)
    data={'items':[dict(base,item='13',exame='B2688881'),dict(base,item='15',exame='B2688882'),
                   dict(base,item='10',codigo='2',sequenciaId='5',totalExames=0,exame=None)],'proxima':False}
   elif path=='/api/pedidos' and q.get('origem')==['97']:
    assert q.get('agrupar')==['true']
    base=dict(pedido='77',codigoPai='77',paciente='Paciente Simulado',atendimento='33',procedimento='Teste Sabin',
              nascimento='1980-01-02',data='2026-12-05',importadoEm='2026-12-05T15:00:00',conferido=True,vinculo=13,noPaciente=13,correspondencias=1)
    data=dict(items=[dict(base,item=i,codigo=i) for i in ['777','778']] if session.get('sabin_import') else [],proxima=False)
   elif path=='/api/sabin/97/pedidos/77/completo':
    data=dict(pedido=dict(codigoPedido=77,observacao='Texto longo '+('x'*3000),exames=[dict(descricaoExame='Anatomopatológico',siglaModalidade='AP'),
                   dict(descricaoExame='Citologia',siglaModalidade='CITO')]),amostraLocal=False,
              itens=[dict(item=i,sincronizado=True,testeAceito=session.get('sabin_pdf',False)) for i in ['777','778']])
   elif path=='/api/sabin/97/itens/777/laudo-teste/recusa':
    data=dict(status='RECUSA_SIMULADA',mensagem='Recusa esperada confirmada (HTTP 422).')
   elif path=='/api/sabin/97/importar':
    session['sabin_import']=True;data=dict(importados=1,sincronizados=1,restantes=0)
   elif path=='/api/sabin/97/itens/777/laudo-teste/aceite':
    session['sabin_pdf']=True;data=dict(status='LAUDO_RECEBIDO')
   elif path=='/api/sabin/97/itens/777/historico':
    data=[dict(em_utc='2026-12-05T15:01:00',usuario='Operador',mensagem='Simulador retornou LAUDO_RECEBIDO.')]
   elif path=='/api/tasy/96/reservas':
    assert body['itens']==[dict(sequencia='4',paciente=13,quantidade=3)]
    data=[dict(exame='B2688883')]
   elif path=='/api/tasy/96/pedidos/5500/completo':
    data=[dict(NR_SEQUENCIA=1,NM_MEDICO='Médico Tasy',NR_CRM='12345',DS_DADO_CLINICO='Teste',exames=['B2688881','B2688882'])]
   elif path=='/api/importacoes/96/executar':
    data={'id':999,'nova':True}
   elif path=='/api/unimed/85/recebimentos':
    data={'items':[dict(item='41',paciente='Paciente Unimed',atendimento='68',recebidoEm='2026-12-05T18:00:00',
        total=3,importado=session.get('mv_import',False))],'proxima':False}
   elif path=='/api/unimed/85/recebimentos/41/importar':
    data={'novo':not session.get('mv_import'),'itens':3};session['mv_import']=True
   elif path=='/api/pedidos' and q.get('origem')==['85']:
    assert q.get('agrupar')==['true'] or q.get('item')
    n=session.get('mv_patient')
    rows=[dict(item=str(80+i),pedido='41',codigoPai='88',codigo=str(i),paciente='Paciente Unimed',atendimento='68',
        exame=session.get('linked_mv',{}).get(str(80+i)) or ('B266000'+str(i) if str(80+i) in session.get('mv_exams',[]) else None),
        vinculo=n,noPaciente=n,correspondencias=int(bool(n)),conferido=session.get('mv_confirm',False),
        procedimento='Material '+str(i),nascimento='2000-02-01',sexo='F') for i in (1,2,3)]
    data={'items':rows if session.get('mv_import') else [],'proxima':False}
   elif path=='/api/unimed/85/pedidos/41/completo':
    items=[dict(item=str(80+i),codigoPai='88',codigo=str(i),procedimento='Material '+str(i),status=None,
        conferido=session.get('mv_confirm',False),exame=session.get('linked_mv',{}).get(str(80+i)) or
        ('B266000'+str(i) if str(80+i) in session.get('mv_exams',[]) else None),paciente=session.get('mv_patient')) for i in (1,2,3)]
    for i in items:
     i['dadosOrigem']={'descricao':i['procedimento']}
     i['medicoIap']='Médica da ficha' if i['exame'] else None
    data=dict(itens=items,dados=dict(paciente='Paciente Unimed',atendimento='68',dtNascimento='2000-02-01',
              nrCarteira='0000044',plano='Plano de teste',leito='A-12',relatorioCli='Linha um\nLinha dois'),
              importadoPor='teste',recebidoEm='2026-12-01T11:00:00',importadoEm='2026-12-05T10:30:00')
   elif path=='/api/unimed/85/pedidos/41/pacientes':
    data={'candidatos':[dict(noPaciente=13,nome='Paciente Unimed',nascimento='2000-02-01',sexo=1,classificacao='OK',criterio='nomeData')]}
   elif path=='/api/exames/disponiveis':
    number=q.get('busca',[''])[0]
    records={'B2611999':dict(exame='B2611999',reservado=True),'2611998':dict(exame='B2611998',reservado=False,dataSaida='2026-12-03')}
    own=records['2611998']
    row=records.get(number,own if not number else None)
    data={'items':[{**row,'tipo':'Anatomopatológico','data':'2026-12-01'}] if row else [],'proxima':False,
          'indisponiveis':[dict(exame=number,motivo='O exame já está vinculado a uma prescrição Tasy.')] if number=='B2611997' else []}
   elif path=='/api/exames/associar':
    number,reserved={'82':('B2611999',True),'83':('B2611998',False)}[body['item']]
    assert body==dict(origem=85,item=body['item'],unidade=2,exame=number,paciente=13,reservado=reserved)
    session.setdefault('linked_mv',{})[body['item']]=number;data={'exame':number}
   elif path=='/api/unimed/85/pedidos/41/conferir':
    assert req.method=='POST' and body['paciente']==13 and body['anterior']==session.get('mv_patient',0)
    session['mv_patient']=13;session['mv_confirm']=True;data={'conferido':True}
    session['mv_confirm_requests']=1+session.get('mv_confirm_requests',0)
   elif path=='/api/unimed/85/pedidos/41/retirar-conferencia':
    assert req.method=='POST' and body==dict(anterior=13,paciente=13)
    session['mv_confirm']=False;data={'conferido':False}
   elif path=='/api/unimed/85/reservas':
    assert body=={'unidade':2,'tipo':3,'itens':[{'item':'81','paciente':13}]}
    session['mv_exams']=['81'];data=[{'item':'81','exame':'B2660001'}]
   elif path=='/api/importacoes/agenda':
    if req.method=='POST':
     assert body=={'origem':7,'versao':0,'ativo':True,'intervalo':5,'horarios':['08:00','15:00']}
     session['import_plan']={**body,'versao':1,'horarios':'08:00,15:00'};data={'gravado':True}
    else:
     data={'origens':[session['import_plan']] if 'import_plan' in session else [],'execucoes':[]}
   elif path=='/api/importacoes/7/executar':
    assert req.method=='POST';data={'id':1,'nova':True}
   elif path=='/api/agenda':
    if req.method=='POST':
     assert body['horario']=='17:35' and body['origens']==[7] and body['cenario']=='negativo'
     session['slot']={**body,'id':1,'versao':1,'responsavel':'teste','proxima':'2026-12-05T17:35:00'};data={'id':1}
    else:
     slots=[session['slot']] if 'slot' in session else []
     runs=[]
     if session.get('dense'):
      slots=[{**session['slot'],'id':n+1,'horario':f'10:{n:02}'} for n in range(40)]
      runs=[dict(id=n+1,origem=7,prevista='2026-12-05T17:35:00',total=113,aceites=56,falhas=57,
                 ignorados=0,encerrada=True,preparada=True,erro=None) for n in range(45)]
     data={'horarios':slots,'execucoes':runs}
   elif path.startswith('/api/agenda/execucoes/') and path.endswith('/itens'):
    start=int(q['depois'][0])
    data={'items':[dict(item=str(i),exame='B26'+f'{i:05}',estado='FALHA' if i%2 else 'ENVIADO',
               detalhe='Recusa simulada (HTTP 422).' if i%2 else 'Aceite simulado (HTTP 200).')
               for i in range(start+1,min(start+50,113)+1)],'proxima':start+50<113}
   elif path=='/api/integracoes/salutem/pedidos': data={'items':[{'id_item_pedido':'31','nm_paciente':'Paciente Fictício','dt_pedido':'11/18/2026 00:00:00','exame':'Biópsia'}]}
   elif path=='/api/salutem/7/importar': session['issued']=True;data={'importados':1}
   elif path=='/api/pacientes':
    assert q['item']==['31'] and q['origem']==['7']
    name=q.get('busca',[''])[0]; searches.append(name)
    match={'noPaciente':1,'nome':'Cadastro Fictício','nascimento':'2000-02-01','sexo':1,
           'cpf':'00000000000','celular':'19000000001','classificacao':'POSSIVEIS','criterio':'semelhanteData'}
    rows=[{'noPaciente':i,'nome':'Candidato de teste '+str(i),'nascimento':'2000-02-01','sexo':0,
           'classificacao':'POSSIVEIS','criterio':'data'} for i in range(2,42)]
    data={'candidatos':[match]+(rows if name=='Paciente Fictício' else [])}
   elif path=='/api/integracoes/salutem/pacientes/associar': session['identified']=True;data={'noPaciente':1}
   elif path.startswith('/api/salutem/7/pedidos/'):
    data={'nm_medico':'Médico da solicitação','crm_medico':'000099-SP','material_biologico':'Fragmentos de teste'}
   elif path=='/api/pedidos':
    list_reads.append(q.get('item'))
    rows=[{'item':'31','paciente':'Paciente Fictício','nascimento':'2000-02-01','cpf':'00000000009','celular':'19000000002','sexo':'M','data':'2026-11-18','importadoEm':'2026-12-05T23:58:00','procedimento':'Biópsia','conferido':session['confirmed'],'exame':session['exam'],'enviado':session.get('sent',False),'laudoDisponivel':session.get('released',False),'statusEnvio':None,'envioEstado':session.get('result'),'envioSimulado':bool(session.get('result')),'noPaciente':1 if session.get('identified') else None,'correspondencias':1 if session.get('identified') else 0,'entrada':session['entrada'],'execucao':session['execucao'],'reserva':1 if session['exam'] else None,'clinica':'Material de teste'}] if session['issued'] else []
    if rows and session.get('label_generated') and rows[0]['exame']:
     rows[0].update(etiquetaSolicitadaEm='2026-12-05T15:03:00',etiquetaSolicitadaPor='teste',
         etiquetaLotePendente=None if session.get('label_confirmed') else 'synthetic',
         etiquetaImpressaEm='2026-12-05T15:05:00' if session.get('label_confirmed') else None,etiquetaImpressaPor='teste')
    if q.get('status') in (['etiquetas_impressas'],['etiquetas_pendentes']):
     rows=[row for row in rows if row['exame'] and bool(session.get('label_confirmed'))==(q['status']==['etiquetas_impressas'])]
    session['date_filter']=q.get('dataPor')
    if session.get('cancel_demo'):
     rows=[dict(item=k,paciente='Teste',statusEnvio='CANCELADO' if session.get('canceled') else None,
          motivoCancelamento=session.get('canceled'),canceladoPor='teste') for k in ['301','302']
          if bool(session.get('canceled'))==(q.get('status')==['cancelados'])]
    if q.get('status')==['prontos']:
     rows=[row for row in rows if row['laudoDisponivel'] and not row['enviado']]
    data={'items':rows,'proxima':False}
   elif path=='/api/integracoes/salutem/conferir': session['confirmed']=body['conferido'];data={}
   elif path=='/api/reservas': assert body['unidade']==1;session['exam']='B2600031';data=[{'exame':'B2600031','item':'31'}]
   elif path=='/api/unidade':
    assert body['anterior'] is None;session[body['etapa']]=body['unidade'];data={}
   elif path=='/api/etiquetas':
    if session.get('label_generated'):
     assert body['novasVias']==['31'] and body['motivo']=='Impressão ilegível' and body['layout']['modelo']=='0925'
     session['repeat_reason']=body['motivo']
    else:
     assert body['layout']['rotacao_zebra']==270 and body['novasVias']==[] and not body.get('motivo')
    session['label_generated']=True
    return r.fulfill(body=b'%PDF-mock',headers={'X-Lote':'synthetic','Content-Type':'application/pdf'})
   elif path=='/api/etiquetas/confirmar':
    assert body==({'origem':7,'lote':'synthetic'} if session.get('repeat_reason') else {'origem':7,'lote':'synthetic','item':'31'})
    session['label_confirmed']=True; data={'confirmado':True}
   elif path=='/api/historico':
    data=[dict(operacao='REIMPRESSÃO CONFIRMADA',exame='B2600031',usuario='teste',data='2026-12-05T15:12:00',motivo=session['repeat_reason'])]
   elif path=='/api/laudos/preparar-simulacao': data={'simulado':True,'prontuario':'123'}
   elif path=='/api/laudos/simular':
    assert body['exame']=='B2600031' and body['cenario'] in ('positivo','negativo') and 'destino' not in body
    session['sent']=body['cenario']=='positivo'
    session['result']='ENVIADO' if session['sent'] else 'FALHA'
    data={'simulado':True,'estado':session['result'],'mensagem':'Aceite simulado.' if session['sent'] else 'Recusa simulada.'}
   elif path=='/api/pedidos/cancelar':
    assert body=={'origem':7,'pedidos':[{'item':'301','exame':None},{'item':'302','exame':None}],'motivo':'Material não coletado'}
    session['canceled']=body['motivo'];data={'cancelados':2,'jaCancelados':0}
   elif path=='/api/desassociar':
    assert body['exame']=='B2600031' and body['motivo']=='Erro de vínculo';session['exam']=None;session['confirmed']=False;data={}
   else: return r.continue_()
   r.fulfill(json=data)
  page.route('**/api/**',mock)
  site=Path(__file__).resolve().parents[1]/'integracao'/'static'
  class Static(SimpleHTTPRequestHandler):
   def do_GET(self):
    self.path=self.path.replace('/assets/', '/')
    if self.path=='/requisicoes/': self.path='/requisicao.html'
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
  page.get_by_role('button',name='Configurações',exact=True).click()
  settings=page.get_by_role('dialog',name='Configurações')
  settings.get_by_label('Tipo de código').select_option('qr')
  settings.get_by_label('Fonte do número').fill('8')
  settings.get_by_label('Lado do código').fill('7.5')
  settings.get_by_role('button',name='Salvar etiqueta').click()
  expect(settings).to_contain_text('Etiqueta salva')
  policy=settings.get_by_role('group',name='Unimed Piracicaba')
  policy.get_by_label('Cadastrar paciente').check()
  policy.get_by_role('button',name='Salvar Unimed Piracicaba').click()
  expect(policy).to_contain_text('Configuração salva')
  page.locator('#fechar').click()
  page.get_by_role('button',name='Configurações',exact=True).click()
  expect(settings.get_by_label('Tipo de código')).to_have_value('qr')
  expect(policy.get_by_label('Cadastrar paciente')).to_be_checked()
  expect(settings.get_by_role('group',name='Clínica Limeira').get_by_label('Cadastrar paciente')).not_to_be_checked()
  page.locator('#fechar').click()
  page.get_by_role('button',name='Buscar no Salutem').click()
  page.get_by_role('checkbox',name='Selecionar pedido 31').check()
  page.locator('#lote').click();page.get_by_role('button',name='Confirmar importação').click()
  row=page.locator('#linhas tr').first
  expect(row).to_contain_text('Data do pedido: 18/11/2026')
  expect(row).to_contain_text('Importação: 05/12/2026 às 23:58')
  expect(page.locator('#data-por')).to_have_value('importacao')
  page.select_option('#data-por','pedido')
  expect(row).to_contain_text('Paciente Fictício')
  assert session['date_filter']==['pedido']
  row.get_by_role('button',name='Abrir').click()
  expect(page.get_by_role('dialog')).to_contain_text('05/12/2026 às 23:58')
  for value in ['Médico da solicitação','000099-SP','Fragmentos de teste']:
   expect(page.get_by_role('dialog')).to_contain_text(value)
  page.locator('#fechar').click()
  expect(row).to_contain_text('Nascimento 01/02/2000')
  expect(row).to_contain_text('Material de teste')
  expect(row.get_by_role('button',name='Confirmar conferência')).to_be_disabled()
  page.set_viewport_size({'width':1920,'height':960})
  assert page.locator('.workspace').bounding_box()['width'] > 1800
  page.set_viewport_size({'width':1360,'height':850})
  reads=len(list_reads)
  expect(row.locator('.identified-name')).to_have_count(0)
  row.get_by_role('button',name='Identificar paciente').click()
  dialog=page.get_by_role('dialog',name='Identificação do paciente')
  rx=dialog.locator('#conteudo > .patient-card')
  search=dialog.get_by_label('Nome para pesquisa')
  results=dialog.get_by_role('region',name='Cadastros encontrados')
  cards=results.locator('.patient-card')
  expect(cards).to_have_count(41)
  stripe_colors(results.locator('.birth-matches .patient-card'))
  for label in ['Paciente Fictício','01/02/2000','000.000.000-09','(19) 00000-0002','Masculino']:
   expect(rx).to_contain_text(label)
  for label in ['Cadastro Fictício','01/02/2000','000.000.000-00','(19) 00000-0001','Feminino']:
   expect(cards.first).to_contain_text(label)
  expect(cards.first).to_contain_text('Nome semelhante e mesmo nascimento')
  expect(cards.nth(1)).to_be_hidden()
  results.get_by_text('Outros cadastros com o mesmo nascimento (40)').click()
  expect(cards.nth(1)).to_be_visible()
  expect(cards.nth(1).locator('dd')).to_have_text(['01/02/2000','—','—','—'])
  for width,height in [(1360,850),(390,700)]:
   page.set_viewport_size({'width':width,'height':height})
   y=rx.bounding_box()['y'],search.bounding_box()['y']
   results.evaluate('el => {el.scrollTop = el.scrollHeight}')
   assert results.evaluate('el => el.scrollTop > 0 && el.clientHeight > 60 && el.scrollWidth <= el.clientWidth')
   assert (rx.bounding_box()['y'],search.bounding_box()['y'])==y
   expect(search).to_be_in_viewport()
  page.set_viewport_size({'width':1360,'height':850})
  search.fill('Cadastro Fictício'); search.press('Enter')
  expect(cards).to_have_count(1)
  expect(rx).to_contain_text('Paciente Fictício')
  assert searches==['Paciente Fictício','Cadastro Fictício']
  cards.first.get_by_role('button',name='Selecionar cadastro').click()
  comparison=page.locator('.patient-comparison')
  expect(comparison).to_contain_text('000.000.000-09')
  expect(comparison).to_contain_text('000.000.000-00')
  page.get_by_role('button',name='Voltar aos candidatos').click()
  expect(search).to_have_value('Cadastro Fictício')
  cards.first.get_by_role('button',name='Selecionar cadastro').click()
  page.get_by_role('button',name='Confirmar paciente').click()
  expect(page.locator('#erro-dialogo')).to_contain_text('justificativa')
  page.get_by_label('Justificativa em caso de divergência').fill('Dados conferidos no teste')
  page.get_by_role('button',name='Confirmar paciente').click()
  expect(row.locator('.identified-name')).to_have_text('Paciente Fictício')
  expect(row.locator('.identified-name')).to_have_css('color','rgb(21, 128, 61)')
  expect(row.get_by_role('button',name='Confirmar conferência')).to_be_enabled()
  assert list_reads[reads:]==[['31']]
  reads=len(list_reads)
  row.get_by_role('button',name='Confirmar conferência').click()
  expect(row).to_contain_text('Conferido')
  row.get_by_role('button',name='Retirar conferência').click()
  row.get_by_role('checkbox').check()
  expect(page.locator('#lote')).to_be_disabled()
  page.get_by_role('button',name='Conferir selecionados').click()
  page.get_by_role('button',name='Confirmar pedidos selecionados').click()
  expect(row).to_contain_text('Conferido')
  expect(row.get_by_role('checkbox')).to_be_checked()
  assert len(list_reads)==reads
  page.get_by_role('checkbox',name='Selecionar pedido 31').check()
  page.locator('#lote').click();page.get_by_role('button',name='Confirmar reserva').click()
  expect(page.locator('#mensagem')).to_contain_text('B2600031')
  reads=len(list_reads)
  page.select_option('#unidade','2');page.get_by_role('button',name='Abrir').click()
  assert len(list_reads)==reads
  page.get_by_role('button',name='Registrar entrada em Unidade B').click()
  assert session['entrada']==2
  page.get_by_role('button',name='Abrir').click()
  page.get_by_role('button',name='Emitir etiqueta').click()
  model=page.get_by_label('Impressora / modelo')
  orientation=page.get_by_label('Orientação do conteúdo na Zebra')
  expect(orientation).to_be_hidden()
  model.select_option('zebra')
  expect(orientation).to_have_value('90')
  expect(page.locator('#conteudo')).to_contain_text('103 × 19 mm')
  expect(page.get_by_label('Motivo da reimpressão')).to_have_count(0)
  orientation.select_option('270')
  page.get_by_role('button',name='Gerar PDF').click()
  download=page.get_by_role('link',name='Baixar PDF novamente')
  confirm=page.get_by_role('button',name='Confirmar impressão',exact=True)
  expect(confirm).to_be_visible()
  for width in (1360,360):
   page.set_viewport_size({'width':width,'height':850})
   link=download.bounding_box(); btn=confirm.bounding_box()
   if width==360:
    assert btn['y']-(link['y']+link['height'])>=12
   else:
    assert btn['x']-(link['x']+link['width'])>=12
  page.set_viewport_size({'width':1360,'height':850})
  page.locator('#fechar').click()
  page.reload()
  page.get_by_role('button',name='Controle de etiquetas').click()
  expect(page.locator('#status')).to_have_value('etiquetas_pendentes')
  expect(row).to_contain_text('A confirmar')
  row.get_by_role('button',name='Confirmar etiqueta').click()
  page.get_by_role('button',name='Confirmar impressão desta etiqueta').click()
  expect(page.locator('#vazio')).to_contain_text('Nenhuma etiqueta a imprimir')
  page.get_by_label('Situação').select_option(label='Impressas')
  expect(page.locator('#data-por')).to_have_value('impressao')
  expect(row).to_contain_text('teste')
  expect(row).to_contain_text('Impressa')
  row.get_by_role('checkbox').check()
  page.get_by_role('button',name='Reimprimir selecionadas').click()
  expect(page.locator('#conteudo')).to_contain_text('nova via')
  expect(orientation).to_have_value('270')
  model.select_option('0925')
  expect(orientation).to_be_hidden()
  page.get_by_role('button',name='Gerar PDF com nova via').click()
  expect(page.locator('#erro-dialogo')).to_contain_text('Informe o motivo')
  page.get_by_label('Motivo da reimpressão').fill('Impressão ilegível')
  page.get_by_role('button',name='Gerar PDF com nova via').click()
  page.get_by_role('button',name='Confirmar impressão',exact=True).click()
  row.get_by_role('button',name='Abrir').click()
  page.get_by_role('button',name='Ver histórico').click()
  expect(page.locator('#conteudo')).to_contain_text('Impressão ilegível')
  expect(page.locator('#conteudo')).to_contain_text('12:12 · teste')
  page.locator('#fechar').click()
  page.get_by_role('button',name='Pedidos importados').click()
  page.get_by_role('button',name='Abrir').click()
  page.get_by_role('button',name='Desassociar exame').click()
  page.get_by_role('button',name='Confirmar desassociação').click()
  expect(page.locator('#erro-dialogo')).to_contain_text('motivo')
  page.get_by_label('Motivo da desassociação').fill('Erro de vínculo')
  page.get_by_role('button',name='Confirmar desassociação').click()
  expect(page.locator('#mensagem')).to_contain_text('desassociado')
  assert session['exam'] is None and session['confirmed'] is False and not errs,errs
  session.update(exam='B2600031', released=True, confirmed=True)
  page.get_by_label('Situação').select_option(label='Prontos para envio')
  row.get_by_role('button',name='Simular envio').click()
  expect(page.locator('#conteudo')).to_contain_text('Prontuário na origem')
  page.get_by_role('button',name='Simular recusa (HTTP 422)').click()
  expect(page.locator('#mensagem')).to_contain_text('Recusa simulada')
  expect(row).to_contain_text('Falha na simulação')
  row.get_by_role('button',name='Repetir simulação').click()
  page.get_by_role('button',name='Simular aceite (HTTP 200)').click()
  expect(page.locator('#vazio')).to_have_text('Nenhum pedido encontrado para os filtros selecionados.')
  page.get_by_label('Situação').select_option(label='Enviados')
  expect(row).to_contain_text('Entrega simulada')
  expect(row.get_by_role('link',name='Ver laudo da simulação')).to_have_attribute('href','api/laudos/enviado?origem=7&item=31&exame=B2600031')
  expect(row.get_by_role('button',name='Simular envio')).to_have_count(0)
  page.get_by_role('button',name='Agendador de laudos').click()
  page.get_by_role('button',name='Novo horário').click()
  page.get_by_label('Horário diário').fill('17:35')
  page.get_by_role('checkbox',name='Clínica Limeira',exact=True).check()
  page.get_by_label('Retorno simulado').select_option('negativo')
  page.get_by_role('button',name='Salvar horário').click()
  slot=page.get_by_role('table',name='Horários').get_by_role('row').nth(1)
  expect(slot).to_contain_text('17:35');expect(slot).to_contain_text('Ativo')
  page.get_by_role('button',name='Editar 17:35').click()
  page.get_by_label('Horário ativo').uncheck()
  page.get_by_role('button',name='Salvar horário').click()
  expect(slot).to_contain_text('Pausado')
  session['dense']=True
  page.get_by_role('button',name='Atualizar',exact=True).click()
  dialog=page.get_by_role('dialog')
  def dlgbutton(name): return dialog.get_by_role('button',name=name,exact=True)
  expect(dialog.locator('tbody tr')).to_have_count(20)
  page.mouse.move(0,0)
  stripe_colors(dialog.locator('tbody tr'))
  dlgbutton('Próxima').click()
  expect(dialog.locator('tbody tr').first).to_contain_text('10:20')
  dlgbutton('Últimas execuções').click()
  dlgbutton('Próxima').click()
  expect(dialog.locator('.agenda-pager')).to_contain_text('21–40 de 45')
  dialog.get_by_role('button',name='Ver pedidos').last.click()
  expect(dialog.locator('tbody tr')).to_have_count(50)
  viewport=dialog.locator('.agenda-scroll')
  viewport.evaluate('(e)=>e.scrollTop=e.scrollHeight')
  assert viewport.evaluate('(e)=>e.scrollTop>0')
  assert abs(dialog.locator('th').first.bounding_box()['y']-viewport.bounding_box()['y'])<3
  for width,height in [(1360,850),(743,620),(390,650)]:
   page.set_viewport_size({'width':width,'height':height})
   assert dialog.evaluate('(d)=>d.scrollWidth<=d.clientWidth+1 && d.scrollHeight<=d.clientHeight+1')
   assert viewport.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
   assert dlgbutton('Próxima').bounding_box()['y']<height-25
  dlgbutton('Próxima').click()
  expect(dialog.locator('tbody tr').first).to_contain_text('B2600051')
  dlgbutton('Próxima').click()
  expect(dialog.locator('.agenda-pager')).to_contain_text('101–113 de 113')
  expect(dlgbutton('Próxima')).to_be_disabled()
  dlgbutton('Anterior').click()
  expect(dialog.locator('tbody tr').first).to_contain_text('B2600051')
  dlgbutton('Voltar à agenda').click()
  expect(dlgbutton('Últimas execuções')).to_have_attribute('aria-pressed','true')
  expect(dialog.locator('.agenda-pager')).to_contain_text('21–40 de 45')
  assert viewport.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
  dlgbutton('Horários').click()
  expect(dialog.get_by_role('table',name='Horários')).to_be_visible()
  assert viewport.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1')
  dialog.get_by_role('button',name='Editar 10:00').click()
  expect(page.locator('dialog.agenda-list')).to_have_count(0)
  page.locator('#fechar').click()
  page.get_by_role('button',name='Agendador de importação',exact=True).click()
  limeira=dialog.get_by_role('row').filter(has_text='Clínica Limeira')
  limeira.get_by_role('button',name='Configurar').click()
  dialog.get_by_label('Horários fixos diários (opcional)').fill('08:00, 15:00')
  dialog.get_by_role('button',name='Salvar programação').click()
  expect(dialog.get_by_role('table')).to_contain_text('5 min')
  expect(dialog.get_by_role('table')).to_contain_text('08:00, 15:00')
  limeira.get_by_role('button',name='Executar agora').click()
  expect(dialog).to_contain_text('Busca solicitada para Clínica Limeira')
  page.locator('#fechar').click()
  session['cancel_demo']=True
  page.select_option('#status','abertos')
  row.get_by_role('button',name='Cancelar pedido').click()
  expect(dialog).to_contain_text('Cancelar pedido 301')
  page.locator('#fechar').click()
  page.locator('#todos').check()
  page.get_by_role('button',name='Cancelar selecionados').click()
  for width in (1360,360):
   page.set_viewport_size({'width':width,'height':850})
   field=dialog.get_by_label('Motivo do cancelamento').bounding_box()
   btn=dialog.get_by_role('button',name='Confirmar cancelamento').bounding_box()
   assert btn['y']-(field['y']+field['height'])>=12
  page.set_viewport_size({'width':1360,'height':850})
  dialog.get_by_role('button',name='Confirmar cancelamento').click()
  expect(page.locator('#erro-dialogo')).to_contain_text('motivo')
  dialog.get_by_label('Motivo do cancelamento').fill('Material não coletado')
  dialog.get_by_role('button',name='Confirmar cancelamento').click()
  expect(page.locator('#mensagem')).to_contain_text('2 pedido(s) cancelado(s)')
  page.select_option('#status','cancelados')
  expect(row).to_contain_text('Cancelado')
  row.get_by_role('button',name='Abrir').click()
  expect(dialog).to_contain_text('Material não coletado')
  page.locator('#fechar').click()
  page.select_option('#unidade','2')
  page.select_option('#origem','85')
  expect(page.locator('#controle-etiquetas')).to_be_visible()
  page.get_by_role('button',name='Buscar no MySQL').click()
  page.get_by_role('button',name='Importar pedido',exact=True).click()
  expect(page.locator('#lista-unimed')).to_contain_text('Importado')
  page.get_by_role('button',name='Verificar importação').click()
  expect(page.locator('#mensagem')).to_contain_text('1 já importado')
  page.get_by_role('button',name='Pedidos importados').click()
  mvrow=page.locator('#linhas tr[data-item="81"]')
  heading=page.locator('#linhas .receipt-head')
  expect(heading).to_have_count(1)
  expect(page.locator('#linhas').get_by_text('Paciente Unimed',exact=True)).to_have_count(1)
  heading.get_by_role('button',name='Ver pedido completo').click()
  for value in ['0000044','Plano de teste','A-12','Linha dois','Não informado pela origem']:
   expect(dialog).to_contain_text(value)
  page.set_viewport_size({'width':390,'height':760})
  content=dialog.locator('#conteudo')
  assert content.evaluate('(el)=>el.scrollHeight>el.clientHeight && el.scrollWidth<=el.clientWidth+1')
  expect(dialog.get_by_role('table',name='Materiais do pedido')).to_contain_text('88 / 3')
  page.set_viewport_size({'width':1360,'height':850})
  expect(dialog.get_by_role('button',name='Identificar paciente da solicitação')).to_be_visible()
  page.locator('#fechar').click()
  expect(page.locator('tr[data-item]').get_by_role('button',name='Identificar paciente')).to_have_count(0)
  heading.get_by_role('button',name='Identificar paciente').click()
  dialog.get_by_role('button',name='Selecionar cadastro').click()
  dialog.get_by_role('button',name='Confirmar paciente').click()
  expect(heading.locator('.identified-name')).to_have_text('Paciente Unimed')
  materials=page.locator('#linhas tr[data-item]')
  expect(materials.get_by_role('button',name='Reservar exame')).to_have_count(3)
  expect(materials.get_by_role('button',name='Associar exame existente')).to_have_count(3)
  assert session['mv_confirm_requests']==1
  assert 24<=mvrow.get_by_role('button',name='Abrir').bounding_box()['height']<=28
  assert mvrow.bounding_box()['height']<=45
  heading.get_by_role('button',name='Ver pedido completo').click()
  dialog.get_by_role('button',name='Retirar conferência').click()
  dialog.get_by_role('button',name='Confirmar retirada').click()
  expect(heading).to_contain_text('Paciente a conferir')
  expect(materials.get_by_role('button',name='Reservar exame')).to_have_count(0)
  page.locator('#todos').check()
  page.locator('#conferir-lote').click()
  dialog.get_by_role('button',name='Confirmar pedidos selecionados').click()
  expect(heading).to_contain_text('Paciente conferido')
  assert session['mv_confirm_requests']==2
  page.locator('#todos').uncheck()
  mvrow.get_by_role('button',name='Reservar exame').click()
  dialog.get_by_role('button',name='Confirmar reserva').click()
  expect(mvrow).to_contain_text('B2660001')
  second=page.locator('#linhas tr[data-item="82"]')
  second.get_by_role('button',name='Associar exame existente').click()
  dialog.get_by_label('Número do exame').fill('B2611999')
  dialog.get_by_role('button',name='Pesquisar',exact=True).click()
  dialog.get_by_role('button',name='Selecionar B2611999').click()
  expect(dialog).to_contain_text('paciente 0 (Reservado)')
  dialog.get_by_role('button',name='Confirmar associação').click()
  expect(second).to_contain_text('B2611999')
  third=page.locator('#linhas tr[data-item="83"]')
  third.get_by_role('button',name='Associar exame existente').click()
  expect(dialog.get_by_role('button',name='Selecionar B2611998')).to_be_visible()
  expect(dialog).to_contain_text('Saída em 03/12/2026')
  dialog.get_by_label('Número do exame').fill('B2611997')
  dialog.get_by_role('button',name='Pesquisar',exact=True).click()
  expect(dialog).to_contain_text('O exame já está vinculado a uma prescrição Tasy.')
  dialog.get_by_label('Número do exame').fill('2611998')
  dialog.get_by_role('button',name='Pesquisar',exact=True).click()
  dialog.get_by_role('button',name='Selecionar B2611998').click()
  expect(dialog).to_contain_text('O exame já pertence a este paciente')
  expect(dialog.get_by_text('Data de saída',exact=True)).to_be_visible()
  expect(dialog.get_by_text('03/12/2026',exact=True)).to_be_visible()
  dialog.get_by_role('button',name='Confirmar associação').click()
  expect(third).to_contain_text('B2611998')
  heading.get_by_role('button',name='Ver pedido completo').click()
  expect(dialog.get_by_role('table',name='Materiais do pedido')).to_contain_text('Médica da ficha')
  page.locator('#fechar').click()
  expect(mvrow).to_contain_text('B2660001')
  page.get_by_role('button',name='Controle de etiquetas').click()
  expect(page.locator('#titulo-fila')).to_have_text('Controle de etiquetas')
  expect(page.get_by_role('button',name='Reservar exames')).to_have_count(0)
  page.select_option('#origem','7')
  expect(page.locator('#fila-salutem')).to_be_visible()
  page.select_option('#origem','96')
  grid=page.locator('#linhas')
  expect(page.locator('#titulo-fila')).to_have_text('Prescrições do Tasy')
  expect(grid.get_by_text('Paciente Tasy Fictício',exact=True)).to_have_count(1)
  expect(grid).to_contain_text('B2688881')
  expect(grid).to_contain_text('B2688882')
  materials=grid.locator('tr[data-item]')
  light=stripe_colors(materials)
  page.locator('#aparencia summary').click()
  page.select_option('#tema','dark')
  dark=stripe_colors(materials)
  assert dark[0]!=light[0] and dark[1]!=light[1]
  page.select_option('#tema','light')
  page.locator('#aparencia summary').click()
  selected=materials.nth(1)
  selected.get_by_role('checkbox').check()
  assert selected.evaluate('(r)=>getComputedStyle(r).backgroundColor') not in light
  selected.get_by_role('checkbox').uncheck()
  assert stripe_colors(materials)==light
  associate='Associar exame existente'
  expect(grid.get_by_role('button',name=associate,exact=True)).to_have_count(1)
  expect(grid.locator('tr[data-item="10"]').get_by_role('button',name=associate,exact=True)).to_be_visible()
  grid.locator('tr[data-item="13"]').get_by_role('button',name='Abrir',exact=True).click()
  expect(dialog.get_by_role('button',name=associate,exact=True)).to_have_count(0)
  page.locator('#fechar').click()
  grid.locator('tr[data-item="10"]').get_by_role('button',name='Abrir',exact=True).click()
  expect(dialog.get_by_role('button',name=associate,exact=True)).to_be_visible()
  page.locator('#fechar').click()
  grid.get_by_role('button',name='Ver pedido completo').click()
  expect(dialog).to_contain_text('Médico Tasy')
  page.locator('#fechar').click()
  grid.get_by_role('button',name='Ajustar quantidade').first.click()
  dialog.get_by_role('spinbutton').fill('3')
  dlgbutton('Confirmar reserva').click()
  expect(page.locator('#mensagem')).to_contain_text('B2688883')
  page.locator('#importar-tasy').click()
  expect(dialog).to_contain_text('Consulta de pendências do Sepaco solicitada.')
  dlgbutton('Programação').click()
  expect(dialog.get_by_role('row').filter(has_text='Hospital Sepaco').get_by_role('button',name='Configurar')).to_be_visible()
  page.locator('#fechar').click()
  page.select_option('#origem','7')
  expect(grid.get_by_text('Paciente Tasy Fictício',exact=True)).to_have_count(0)
  expect(page.locator('#controle-etiquetas')).to_be_visible()
  page.select_option('#origem','97')
  sim=page.locator('#fila-sabin')
  sim.get_by_role('button',name='Importar pendentes').click()
  expect(grid.get_by_text('Paciente Simulado',exact=True)).to_have_count(1)
  expect(grid.get_by_role('button',name='Reservar exame',exact=True)).to_have_count(2)
  expect(page.locator('#controle-etiquetas')).to_be_visible()
  grid.get_by_role('button',name='Ver pedido completo').click()
  dlgbutton('Testar recusa').first.click()
  expect(dialog.get_by_role('status')).to_contain_text('Recusa esperada confirmada')
  dlgbutton('Enviar PDF de teste').first.click()
  expect(dialog.get_by_role('status')).to_contain_text('PDF de teste recebido')
  page.set_viewport_size(dict(width=390,height=640))
  dialog.locator('summary').click()
  assert dialog.evaluate('e=>e.getBoundingClientRect().bottom<=innerHeight && e.getBoundingClientRect().right<=innerWidth')
  assert dialog.locator('#conteudo').evaluate('e=>{e.scrollTop=e.scrollHeight;return e.scrollTop>0 && e.scrollWidth<=e.clientWidth+1}')
  expect(dialog.get_by_role('button',name='Fechar')).to_be_in_viewport()
  page.locator('#fechar').click()
  page.select_option('#origem','7')
  expect(sim).to_be_hidden()
  from browser_requisicao import exercise
  exercise(page,'http://127.0.0.1:'+str(http.server_port))
  piloto=browser.new_page()
  sessao_piloto={'ativa':False}
  def acesso_piloto(route):
   assert route.request.method=='POST'
   sessao_piloto['ativa']=route.request.url.endswith('/login')
   route.fulfill(json={})
  def pedidos_piloto(route):
   if sessao_piloto['ativa']:
    route.fulfill(json=dict(total=12,comExame=7,items=[],proxima=False))
   else:
    route.fulfill(status=401,json={})
  piloto.route('**/pedidos?*',pedidos_piloto)
  piloto.route('**/login',acesso_piloto)
  piloto.route('**/logout',acesso_piloto)
  piloto.goto('http://127.0.0.1:'+str(http.server_port)+'/piloto_ame.html')
  expect(piloto.get_by_role('heading',name='Acesso às integrações')).to_be_visible()
  expect(piloto.get_by_role('table')).not_to_be_visible()
  piloto.get_by_label('Usuário').fill('operador')
  piloto.get_by_label('Senha').fill('ficticia')
  piloto.get_by_role('button',name='Entrar').click()
  expect(piloto.locator('#msg')).to_contain_text('12 pedidos')
  piloto.get_by_role('button',name='Sair').click()
  expect(piloto.get_by_label('Usuário')).to_be_visible()
  expect(piloto.get_by_role('table')).not_to_be_visible()
  assert not errs,errs
  browser.close();http.shutdown();http.server_close()
  print('OK · navegação em Chromium, sessão, importação, conferência, reserva, unidade, configurador de etiquetas e desassociação com motivo.')
run()
