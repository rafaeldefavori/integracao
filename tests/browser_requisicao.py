"""Navegação do portal externo com credenciais e conteúdo fictícios."""
from playwright.sync_api import expect

def exercise(page,base):
    session={'login':False,'row':None}
    def api(route):
        req=route.request
        from urllib.parse import urlsplit
        p=urlsplit(req.url).path.split('/requisicoes/api/')[-1]
        if p=='login':
            session['login']=True;data={}
        elif not session['login']:return route.fulfill(status=401,json={'detail':'Entre com sua conta do Laudo Online.'})
        elif p=='contexto':data=dict(usuario='Clínica fictícia',tipos=['CITO','ANATO'],origens=[dict(id=17,nome='Origem A')],procedencias=['Procedência A'])
        elif p=='pedidos' and req.method=='GET': data=[]
        elif p=='pedidos' and req.method=='POST':
            f=req.post_data_json
            assert (f['origem'],f['tipo'],f['procedencia'])==(17,'CITO','Procedência A')
            assert f['dados']['Pesquisa']=='HPV de alto risco'
            session['row']=data=dict(id=123,versao=1,form=f,travada=False,documentos=[])
        elif p=='pedidos/123/anexos' and req.method=='POST':
            session['row']['documentos']=[dict(id='1',titulo='Imagem de teste',mime='image/png',nome='teste.png',autor='clínica',criado='2026-12-06T12:00:00',situacao='Aguardando importação')]
            session['row']['travada']=True;data={'id':'1'}
        elif p=='pedidos/123/anexos/1':
            import base64
            return route.fulfill(content_type='image/png',body=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO5WNZkAAAAASUVORK5CYII='))
        elif p=='pedidos/123':data=session['row']
        else:raise AssertionError(p)
        route.fulfill(json=data)
    page.route('**/requisicoes/api/**',api)
    page.goto(base+'/requisicoes/')
    page.get_by_label('Usuário',exact=True).fill('clinica');page.get_by_label('Senha',exact=True).fill('teste');page.get_by_role('button',name='Entrar',exact=True).click()
    page.get_by_role('button',name='Nova requisição').click()
    page.locator('select[name=tipo]').select_option('ANATO')
    page.get_by_label('Frasco 01',exact=True).fill('Material proximal')
    page.get_by_role('button',name='Adicionar frasco').click()
    page.get_by_label('Frasco 02',exact=True).fill('Material distal')
    expect(page.get_by_label('Frasco 01',exact=True)).to_have_value('Material proximal')
    page.locator('#frascos .frasco').last.get_by_role('button',name='Remover').click()
    expect(page.locator('#frascos .frasco')).to_have_count(1)
    for field,v in [('tipo','CITO'),('origem','17'),('procedencia','Procedência A'),('sexo','F')]:
        page.locator(f'select[name="{field}"]').select_option(v)
    for field,v in [('nome','Paciente fictícia'),('nascimento','1980-02-03'),('medico','Médico fictício'),('material','Colo')]:
        page.locator(f'[name="{field}"]').fill(v)
    page.get_by_label('HPV de alto risco').check()
    page.get_by_role('button',name='Salvar requisição').click()
    expect(page.get_by_role('heading',name='Requisição nº 123')).to_be_visible()
    page.get_by_label('Descrição',exact=True).fill('Imagem de teste');page.locator('[type=file]').set_input_files(dict(name='teste.png',mimeType='image/png',buffer=b'fixture'))
    page.get_by_role('button',name='Anexar documento').click()
    expect(page.locator('[name=nome]')).to_be_disabled();expect(page.get_by_role('button',name='Anexar documento')).to_be_enabled()
    page.get_by_role('link',name='Visualizar',exact=True).click()
    expect(page.locator('dialog.visualizador img')).to_be_visible()
    page.get_by_role('button',name='Fechar',exact=True).click()
