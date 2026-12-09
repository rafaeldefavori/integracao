"""Recepção do Albert Sabin. Somente a identificação local usa a amostra do IAP."""
import json
from . import cadastros_reserva
from . import paciente_importacao as pi, pacientes, sabin
from .db import conflict, event, one, unit_ok
from .numeracao import ALOCAR_E_CRIAR_FICHAS
from .tasy_operacao import app_lock


def batch(c,client,origin,local):
    samples=[]
    if local:
        samples=c.execute("""SELECT TOP(2) Nome_Paciente,CAST(Data_Nascimento AS date),CASE Sexo WHEN 1 THEN 'F' WHEN 2 THEN 'M' END
            FROM dbo.T_Pacientes WHERE No_Paciente>0 AND LTRIM(RTRIM(Nome_Paciente)) LIKE N'% %'
            AND Data_Nascimento BETWEEN '19000101' AND GETDATE() AND Sexo IN (1,2)
            ORDER BY No_Paciente DESC""").fetchall()
        if not samples:
            conflict('Nenhum cadastro com nome completo, sexo e nascimento disponível para a simulação. Use o lote fictício.')
    data=sabin.call(client,'POST','/_simulador/lotes')
    if local:
        keys=data.get('codigosPedidos',[])
        if len(keys)!=2 or len(set(keys))!=2 or not all(type(k) is int and k>0 for k in keys):
            conflict('O simulador não retornou as chaves dos pedidos criados. Atualize o simulador.')
        for key,row in zip(keys,samples):
            c.execute('INSERT dbo.IntegradorSabinAmostra(origem,pedido,nome,nascimento,sexo) VALUES(?,?,?,?,?)',origin,key,*row)
    return dict(data,pacientesLocais=len(samples))


def header(c,origin,pedido):
    return one(c.execute("""SELECT TOP(1) nm_paciente,dt_nascimento,cpf,vinculo,sexo,celular FROM dbo.IntegradorFilaSabin
        WHERE id_origem_int=? AND pedido=? ORDER BY id_item_pedido""",origin,pedido),'Pedido Sabin não localizado.')


def candidates(c,origin,pedido,query):
    r=header(c,origin,pedido)
    return pacientes.candidates(c,*r[:4],query)


def auto_patient(c,origin,pedido,user):
    check,create=pi.policy(c,origin)
    if not (check or create):
        return
    r=header(c,origin,pedido)
    patient,new,reason=pi.identify(c,dict(nm_paciente=r[0],dt_nascimento=r[1],cpf=r[2],sexo=r[4],celular=r[5]),create,user)
    checked=bool(check and patient)
    c.execute("""UPDATE dbo.IntegradorPedido SET sabin_paciente=?,paciente_conferido=?,conferido_por=?,
        conferido_utc=CASE WHEN ?=1 THEN SYSUTCDATETIME() END WHERE origem=? AND pedido=?""",
        patient,patient if checked else None,user if checked else None,int(checked),origin,pedido)
    pi.record(c,origin,pedido,patient,new,checked,reason,user)


def confirm(c,origin,pedido,previous,patient,reason,user,checked=True):
    h=header(c,origin,pedido)
    old,confirmed=one(c.execute("""SELECT sabin_paciente,paciente_conferido FROM dbo.IntegradorPedido WITH(UPDLOCK,HOLDLOCK)
        WHERE origem=? AND pedido=?""",origin,pedido),'Pedido não localizado.')
    if (old or 0)!=previous or (not checked and old!=patient):
        conflict('A identificação mudou. Atualize a lista.')
    if not c.execute("""SELECT 1 FROM dbo.IntegradorFilaSabin WHERE id_origem_int=? AND pedido=? AND iap_status IS NULL""",origin,pedido).fetchone():
        conflict('Nenhum item disponível para conferência.')
    if old==patient and (confirmed==patient)==checked:
        return
    if c.execute("""SELECT 1 FROM dbo.IntegradorSabinItem WHERE origem=? AND pedido=? AND exame_iap IS NOT NULL""",origin,pedido).fetchone():
        conflict('Há exame vinculado a esta solicitação. A conferência não pode ser alterada.')
    matched=one(c.execute("""SELECT CASE WHEN Nome_Paciente COLLATE Latin1_General_CI_AI=? AND CAST(Data_Nascimento AS date)=?
        THEN 1 ELSE 0 END FROM dbo.T_Pacientes WHERE No_Paciente=? AND No_Paciente>0""",h[0],h[1],patient),'Paciente IAP não localizado.')[0]
    if checked and not matched and not reason.strip() and old!=patient:
        conflict('Justifique a divergência de nome ou nascimento.')
    c.execute("""UPDATE dbo.IntegradorPedido SET sabin_paciente=?,paciente_conferido=?,conferido_por=?,
        conferido_utc=CASE WHEN ?=1 THEN SYSUTCDATETIME() END WHERE origem=? AND pedido=?""",
        patient,patient if checked else None,user if checked else None,int(checked),origin,pedido)
    c.execute('INSERT dbo.IntegradorPedidoConferencia(origem,pedido,paciente,usuario,justificativa,acao) VALUES(?,?,?,?,?,?)',
              origin,pedido,patient,user,reason.strip() or None,'CONFERÊNCIA' if checked else 'CONFERÊNCIA RETIRADA')


def detail(c,origin,pedido):
    rows=c.execute("""SELECT s.cabecalho,s.material,s.item,s.exame_iap,s.sincronizado_utc,s.laudo_teste_utc,d.nome,d.nascimento,d.sexo
        FROM dbo.IntegradorSabinItem s LEFT JOIN dbo.IntegradorSabinAmostra d ON d.origem=s.origem AND d.pedido=s.pedido
        WHERE s.origem=? AND s.pedido=? ORDER BY s.item""",origin,pedido).fetchall()
    if not rows:
        conflict('Pedido Sabin não localizado.')
    raw=dict(json.loads(rows[0][0]),exames=[json.loads(r.material) for r in rows])
    return dict(pedido=raw,amostraLocal=bool(rows[0].nome),itens=[dict(item=str(r.item),exame=r.exame_iap,
                sincronizado=bool(r.sincronizado_utc),testeAceito=bool(r.laudo_teste_utc)) for r in rows])


def reserve(c,origin,item,patient,unit,kind,user):
    r=one(c.execute("""SELECT iap_id_exame,iap_status,iap_conferido,vinculo,dt_pedido,nm_medico,observacao_pedido,integrador_recebido_em
        FROM dbo.IntegradorFilaSabin WHERE id_origem_int=? AND id_item_pedido=?""",origin,item),'Item Sabin não localizado.')
    if r.iap_status or not r.iap_conferido or r.vinculo!=patient:
        conflict('Confira o paciente e a situação do item antes de reservar.')
    if r.iap_id_exame:
        return dict(item=str(item),exame=r.iap_id_exame.strip())
    unit_ok(c,unit)
    prefix=one(c.execute("SELECT Prefixo_Codigo FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=? AND Prefixo_Codigo LIKE '[A-Z]'",kind),'Selecione o tipo de exame.')[0].strip()
    yr=c.execute('SELECT YEAR(GETDATE())').fetchval()
    app_lock(c,f'IAP_ID_EXAME_{prefix}{yr%100:02}')
    cfg=c.execute('SELECT ORIGEM,PROCEDENCIA,NO_MEDICO_PADRAO FROM dbo.t_config_integracoes WHERE id_origem_int=?',origin).fetchone()
    try:
        payment=int(cfg[0] or 0)
    except (ValueError,TypeError):
        conflict('Confira a origem de pagamento do Albert Sabin.')
    dados=json.loads(c.execute("SELECT cabecalho FROM dbo.IntegradorSabinItem WHERE origem=? AND item=?",origin,item).fetchval())
    solicitante=dados.get('solicitante') or {}
    crm=solicitante.get('numeroConselho') if (solicitante.get('tipoConselho') or 'CRM').upper()=='CRM' else None
    doctor=cadastros_reserva.medico(c,crm,r.nm_medico,cfg[2])
    convenio=cadastros_reserva.convenio(c,(dados.get('convenio') or {}).get('descricaoConvenio'))
    exam=c.execute("""DECLARE @pac int=?,@tipo int=?,@med int=?,@pag int=?,@proced nvarchar(255)=?,@unidade int=?,
        @data datetime2=?,@clinica nvarchar(max)=?,@prefixo char(1)=?,@ano smallint=?,@restam int=1,@entrada datetime2=?,@convenio int=?;
        DECLARE @nums TABLE(exame nvarchar(9) PRIMARY KEY);
        """+ALOCAR_E_CRIAR_FICHAS+"SELECT exame FROM @nums",patient,kind,doctor,payment,cfg[1],unit,r.dt_pedido,r.observacao_pedido or '',prefix,yr,r.integrador_recebido_em,convenio).fetchval()
    one(c.execute("""UPDATE dbo.IntegradorSabinItem SET exame_iap=? OUTPUT inserted.item WHERE origem=? AND item=? AND exame_iap IS NULL""",exam,origin,item),'O vínculo do item mudou.')
    event(c,origin,item,exam,'RESERVA',unit,user)
    return dict(item=str(item),exame=exam)
