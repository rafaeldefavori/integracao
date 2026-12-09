"""Recepção MV Piracicaba. O MySQL da FastAPI é somente uma fonte de leitura."""
import json
from datetime import date

from fastapi import HTTPException

from .rastreio import registrar
from . import pacientes, paciente_importacao
from .mysql_unimed import mysql_reader
from .db import ORIGENS_CADASTRADAS, conflict, event, one, records, unit_ok

PAGE = 25
PROJECTION = """SELECT c.BANCO_IP AS BANCO_IP,c.BANCO_PORTA AS BANCO_PORTA,c.BANCO_DATABASE AS BANCO_DATABASE,
    c.BANCO_USER AS BANCO_USER,c.BANCO_SENHA AS BANCO_SENHA,c.ENDPOINT_LISTAGEM AS ENDPOINT_LISTAGEM,
    c.ORIGEM AS ORIGEM,c.PROCEDENCIA AS PROCEDENCIA,c.NO_MEDICO_PADRAO AS NO_MEDICO_PADRAO
    FROM dbo.t_config_integracoes c WHERE c.id_origem_int=?"""


def check_origin(c, origin, *, write=False):
    row = c.execute(ORIGENS_CADASTRADAS + ' AND c.id_origem_int=?', origin).fetchone()
    if not row or row.situacao not in ('unimed', 'unimed_inativa'):
        raise HTTPException(404, 'Selecione a origem Unimed Piracicaba.')
    if write and row.situacao != 'unimed':
        conflict('Ative a origem Unimed Piracicaba na configuração de homologação.')


def config(c, origin):
    return c.execute(PROJECTION, origin).fetchone()


def legacy_source(cfg, origin):
    base = (cfg.ENDPOINT_LISTAGEM or '').strip().split('?', 1)[0].rstrip('/')
    suffix = '/api/v1/recebimentos/pendentes'
    if base.lower().endswith(suffix):
        base = base[:-len(suffix)]
    return base or f'mysql:unimed-piracicaba:{origin}/{cfg.BANCO_DATABASE.strip()}'


def browse(c, origin, before, search):
    where, params = [], []
    if before:
        where.append('id < %s')
        params.append(before)
    if search:
        where.append("(paciente LIKE %s ESCAPE '!' OR CAST(id AS CHAR)=%s OR CAST(atendimento AS CHAR)=%s)")
        params += [search.replace('!', '!!').replace('%', '!%').replace('_', '!_')+'%', search, search]
    condition = ' WHERE ' + ' AND '.join(where) if where else ''
    with mysql_reader(config(c, origin)) as cur:
        cur.execute("""SELECT id,paciente,atendimento,received_at,JSON_LENGTH(payload,'$.itens')
            FROM receipts""" + condition + ' ORDER BY id DESC LIMIT %s', [*params, PAGE+1])
        rows = cur.fetchall()
    page = rows[:PAGE]
    imported = set()
    if page:
        slots = ','.join('?' for _ in page)
        imported = {r[0] for r in c.execute(f'SELECT pedido FROM dbo.IntegradorPedido WHERE origem=? AND pedido IN ({slots})',
                                             origin, *(r[0] for r in page))}
    return dict(items=[dict(item=str(i), paciente=name, atendimento=str(a), recebidoEm=d,
                            total=n, importado=i in imported) for i,name,a,d,n in page], proxima=len(rows)>PAGE)


def decode(raw):
    try:
        data = json.loads(raw)
        birth = date.fromisoformat(data['dtNascimento'])
        name, attendance = data['paciente'], data['atendimento']
        if not isinstance(name,str) or len(name.encode('utf-16-le')) > 200 or type(attendance) is not int:
            raise ValueError
        pairs = {}
        for item in data['itens']:
            key = item['codigoPai'], item['codigo']
            desc = item['descricao']
            if (not all(type(n) is int and -(2**63)<=n<2**63 for n in (*key, attendance))
                    or not isinstance(desc,str) or len(desc.encode('utf-16-le'))>200):
                raise ValueError
            if key in pairs:
                conflict('O recebimento contém dois itens com o mesmo código pai e código. Confira a origem.')
            pairs[key] = desc
        if not pairs:
            raise ValueError
        return data, birth, pairs
    except (TypeError, ValueError, KeyError, OverflowError):
        conflict('O conteúdo do recebimento está incompleto ou incompatível com a FastAPI da Unimed.')


def import_order(c, origin, receipt, user):
    cfg = config(c, origin)
    with mysql_reader(cfg) as cur:
        cur.execute('SELECT received_at,CAST(payload AS CHAR CHARACTER SET utf8mb4) FROM receipts WHERE id=%s', (receipt,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404, 'Recebimento não encontrado no MySQL.')
    return persist(c,origin,receipt,user,legacy_source(cfg,origin),*row)


def persist(c,origin,receipt,user,marker,received,raw):
    data, birth, pairs = decode(raw)
    # O Delphi também bloqueia primeiro o recebimento, inclusive enquanto ele ainda não existe.
    old = c.execute("""SELECT UrlApi,Payload,CASE WHEN RecebidoEmUtc=CAST(? AS datetime2(3)) THEN 1 ELSE 0 END
        FROM dbo.T_Unimed_Recebimentos WITH(UPDLOCK,HOLDLOCK) WHERE IdRecebimento=?""", received, receipt).fetchone()
    if old and (old[0]!=marker or json.loads(old[1])!=data or not old[2]):
        conflict('O recebimento já existe no IAP com outra origem ou conteúdo.')
    # O legado da Unimed possui um identificador global de recebimento.
    if c.execute("SELECT 1 FROM dbo.IntegradorPedido p JOIN (" + ORIGENS_CADASTRADAS + """) o
                ON o.id=p.origem WHERE p.pedido=? AND p.origem<>? AND o.situacao IN ('unimed','unimed_inativa')""",
                 receipt, origin).fetchone():
        conflict('Este recebimento da Unimed já está associado a outra origem.')
    existing = c.execute('SELECT 1 FROM dbo.IntegradorPedido WITH(UPDLOCK,HOLDLOCK) WHERE origem=? AND pedido=?',
                         origin, receipt).fetchone()
    if not old:
        c.execute("""INSERT dbo.T_Unimed_Recebimentos(IdRecebimento,UrlApi,RecebidoEmUtc,Payload,UsuarioImportacao)
                  VALUES(?,?,?,CAST(? AS nvarchar(max)),?)""", receipt, marker, received, raw, user)
    legacy = {}
    for item_id,parent,code,desc in c.execute("""SELECT IdItem,CodigoPai,Codigo,Descricao FROM dbo.T_Unimed_Itens
            WITH(UPDLOCK,HOLDLOCK) WHERE IdRecebimento=?""", receipt).fetchall():
        if (parent,code) in legacy:
            conflict('Há itens duplicados neste pedido no integrador legado.')
        legacy[parent,code] = item_id,desc
    if old and {k:v[1] for k,v in legacy.items()} != pairs:
        conflict('Os itens do recebimento divergem do cadastro legado.')
    if not existing:
        c.execute("""INSERT dbo.IntegradorPedido(origem,pedido,atendimento,nome,recebido_utc,importado_por)
                  VALUES(?,?,?,?,?,?)""", origin, receipt, data['atendimento'], data['paciente'], received, user)
    for (parent,code),desc in sorted(pairs.items()):
        other = c.execute("""SELECT pedido,item_legado FROM dbo.IntegradorPedidoItem WITH(UPDLOCK,HOLDLOCK)
            WHERE origem=? AND codigo_pai=? AND codigo=?""", origin, parent, code).fetchone()
        if other and other[0]!=receipt:
            conflict(f'O item {parent}/{code} já pertence a outro pedido desta origem.')
        if c.execute("""SELECT TOP (1) 1 FROM dbo.T_Unimed_Itens i JOIN dbo.T_Unimed_Recebimentos r
                ON r.IdRecebimento=i.IdRecebimento WHERE i.CodigoPai=? AND i.Codigo=? AND i.IdRecebimento<>?
                AND r.UrlApi=?""", parent,code,receipt,marker).fetchone():
            conflict(f'O item {parent}/{code} já consta em outro recebimento legado.')
        if not old:
            item_id = c.execute("""INSERT dbo.T_Unimed_Itens(IdRecebimento,CodigoPai,Codigo,Descricao)
                OUTPUT inserted.IdItem VALUES(?,?,?,?)""", receipt,parent,code,desc).fetchone()[0]
        else:
            item_id = legacy[parent,code][0]
        registrar(c,origin,receipt,item_id)
        if other and other[1]!=item_id:
            conflict('O identificador do item legado mudou. Confira o recebimento.')
        if not other:
            c.execute("""INSERT dbo.IntegradorPedidoItem(origem,pedido,codigo_pai,codigo,descricao,item_legado)
                         VALUES(?,?,?,?,?,?)""",origin,receipt,parent,code,desc,item_id)
    if not existing:
        check,create=paciente_importacao.policy(c,origin)
        if check or create:
            current=order(c,origin,receipt)[0] or 0
            # Um vínculo anterior só pode ser conferido se a mesma pessoa for identificada.
            worked=old and c.execute("""SELECT TOP(1) 1 FROM dbo.IntegradorFilaUnimed
                WHERE id_origem_int=? AND pedido=? AND (iap_status IS NOT NULL OR iap_id_exame IS NOT NULL)""",
                origin,receipt).fetchone()
            if not worked:
                patient,new,reason=paciente_importacao.identify(c,dict(nm_paciente=data["paciente"],dt_nascimento=birth,
                    cpf=data.get("nrCpf"),sexo=data.get("sexo"),celular=data.get("telefone")),create and not current,user)
                if current and patient!=current:
                    patient=None
                    reason="Confira a identificação do paciente já vinculado no integrador legado."
                checked=bool(check and patient)
                if checked:
                    confirm(c,origin,receipt,current,patient,reason,user)
                elif new:
                    c.execute("EXEC dbo.Unimed_VincularPaciente @Id=?,@Anterior=0,@Paciente=?,@Usuario=?",receipt,patient,user)
                paciente_importacao.record(c,origin,receipt,patient,new,checked,reason,user)
    return dict(novo=not existing, itens=len(pairs))


def list_orders(c, origin, before, search, status):
    criteria, params = ['p.origem=?'], [origin]
    if before:
        criteria.append('p.pedido<?')
        params.append(before)
    if search:
        criteria.append("""(p.nome LIKE ? OR CONVERT(varchar(24),p.pedido)=? OR CONVERT(varchar(24),p.atendimento)=?
            OR EXISTS(SELECT 1 FROM dbo.IntegradorPedidoItem i JOIN dbo.T_Unimed_Exames_Vinculo v ON v.IdItem=i.item_legado
                WHERE i.origem=p.origem AND i.pedido=p.pedido AND v.IdExame=?))""")
        params.extend([search.replace('[','[[]').replace('%','[%]').replace('_','[_]')+'%', search, search, search])
    if status in ('pendentes','reservados'):
        pending = """EXISTS(SELECT 1 FROM dbo.IntegradorPedidoItem i WHERE i.origem=p.origem AND i.pedido=p.pedido
                    AND NOT EXISTS(SELECT 1 FROM dbo.T_Unimed_Exames_Vinculo v WHERE v.IdItem=i.item_legado))"""
        criteria.append(pending if status=='pendentes' else 'NOT '+pending)
    rows = records(c.execute("""SELECT TOP (?) p.pedido,p.atendimento,p.nome,p.recebido_utc,p.importado_utc,
            p.paciente_conferido,r.NoPaciente,r.Payload
        FROM dbo.IntegradorPedido p JOIN dbo.T_Unimed_Recebimentos r ON r.IdRecebimento=p.pedido
        WHERE """+' AND '.join(criteria)+' ORDER BY p.pedido DESC',PAGE+1,*params))
    result = {}
    for row in rows[:PAGE]:
        d = json.loads(row['Payload'])
        patient = row['NoPaciente']
        result[row['pedido']] = dict(item=str(row['pedido']), atendimento=str(row['atendimento']), paciente=row['nome'],
            recebidoEm=row['recebido_utc'], importadoEm=row['importado_utc'], noPaciente=patient, correspondencias=int(bool(patient)),
            conferido=bool(patient and row['paciente_conferido']==patient), nascimento=d.get('dtNascimento'),
            cpf=d.get('nrCpf'), celular=d.get('telefone'), sexo=d.get('sexo'), procedimento=d.get('procedimento'),
            medicoSolicitante=d.get('medicoSolicitante'), crmSolicitante=d.get('crmSolicitante'),
            material=d.get('naturezaMaterial'), diagnostico=d.get('diagnostico'), diagnosticoCli=d.get('diagnosticoCli'),
            relatorioCli=d.get('relatorioCli'), itens=[])
    if result:
        slots = ','.join('?' for _ in result)
        for receipt,parent,code,desc,exam,res,entry,execution in c.execute(f"""SELECT i.pedido,i.codigo_pai,i.codigo,i.descricao,
            v.IdExame,COALESCE(e.unidade_reserva,a.unidade_reserva),COALESCE(e.unidade_entrada,a.unidade_entrada),
            COALESCE(e.unidade_execucao,a.unidade_execucao)
            FROM dbo.IntegradorPedidoItem i LEFT JOIN dbo.T_Unimed_Exames_Vinculo v ON v.IdItem=i.item_legado
            LEFT JOIN dbo.T_Exames e ON e.Id_Exame=v.IdExame LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=v.IdExame
            WHERE i.origem=? AND i.pedido IN ({slots}) ORDER BY i.pedido,i.codigo_pai,i.codigo,v.IdExame""",origin,*result):
            result[receipt]['itens'].append(dict(codigoPai=str(parent),codigo=str(code),descricao=desc,exame=exam,
                                                  reserva=res,entrada=entry,execucao=execution))
    return dict(items=list(result.values()), proxima=len(rows)>PAGE)


def receipt_items(c,origin,receipt):
    rows=records(c.execute("""SELECT CONVERT(varchar(20),f.id_item_pedido) AS item,
        CONVERT(varchar(20),f.codigo_pai) AS codigoPai,CONVERT(varchar(20),f.codigo) AS codigo,
        f.exame AS procedimento,f.iap_conferido AS conferido,f.iap_status AS status,
        f.iap_id_exame AS exame,f.vinculo AS paciente,m.Nome_Medico AS medicoIap
        FROM dbo.IntegradorFilaUnimed f
        LEFT JOIN dbo.T_Exames e ON e.Id_Exame=f.iap_id_exame
        LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=f.iap_id_exame
        LEFT JOIN dbo.T_Medicos m ON m.No_Medico=NULLIF(COALESCE(e.No_Medico,a.No_Medico),0)
        WHERE f.id_origem_int=? AND f.pedido=? ORDER BY f.codigo_pai,f.codigo""",origin,receipt))
    if not rows:
        raise HTTPException(404,"Pedido não encontrado nesta origem.")
    return rows


def receipt_detail(c,origin,receipt):
    row=c.execute("""SELECT r.Payload,p.recebido_utc,p.importado_utc,p.importado_por,p.conferido_utc,p.conferido_por
        FROM dbo.IntegradorPedido p JOIN dbo.T_Unimed_Recebimentos r ON r.IdRecebimento=p.pedido
        WHERE p.origem=? AND p.pedido=?""",origin,receipt).fetchone()
    if not row:
        raise HTTPException(404,"Pedido não encontrado nesta origem.")
    data=json.loads(row.Payload,parse_int=str)
    original={(i['codigoPai'],i['codigo']):i for i in data.pop('itens',[])}
    items=receipt_items(c,origin,receipt)
    for item in items:
        item['dadosOrigem']=original.get((item['codigoPai'],item['codigo']),{})
    return dict(dados=data,itens=items,recebidoEm=row.recebido_utc,importadoEm=row.importado_utc,
                importadoPor=row.importado_por,conferidoEm=row.conferido_utc,conferidoPor=row.conferido_por)


def order(c, origin, receipt, *, lock=False):
    hint = ' WITH(UPDLOCK,HOLDLOCK)' if lock else ''
    return one(c.execute(f"""SELECT r.NoPaciente,r.Payload,p.paciente_conferido FROM dbo.T_Unimed_Recebimentos r{hint}
        JOIN dbo.IntegradorPedido p{hint} ON p.pedido=r.IdRecebimento WHERE p.origem=? AND p.pedido=?""",
                         origin,receipt), 'Pedido não encontrado nesta origem.')


def search_patient(c, origin, receipt, query):
    patient,raw,_ = order(c,origin,receipt)
    data = json.loads(raw)
    return pacientes.candidates(c,data['paciente'], date.fromisoformat(data['dtNascimento']), data.get('nrCpf'), patient, query)


def confirm(c, origin, receipt, previous, patient, reason, user):
    current,raw,confirmed = order(c,origin,receipt,lock=True)
    if (current or 0) != previous:
        conflict('O vínculo foi alterado por outro operador. Atualize o pedido.')
    data = json.loads(raw)
    matched = one(c.execute("""SELECT CASE WHEN Nome_Paciente COLLATE Latin1_General_CI_AI=?
        AND CONVERT(date,Data_Nascimento)=CAST(? AS date) THEN 1 ELSE 0 END FROM dbo.T_Pacientes
        WITH(HOLDLOCK) WHERE No_Paciente=? AND No_Paciente>0""",data['paciente'].strip(),data['dtNascimento'],patient),
                  'Selecione um paciente IAP cadastrado.')
    if current==patient and confirmed==patient:
        return
    if not c.execute("""SELECT TOP(1) 1 FROM dbo.IntegradorFilaUnimed
            WHERE id_origem_int=? AND pedido=? AND iap_status IS NULL""",origin,receipt).fetchone():
        conflict("A solicitação não possui materiais disponíveis para conferência.")
    if not matched[0] and not reason and current!=patient:
        conflict('Informe a justificativa da divergência de nome ou nascimento.')
    if current!=patient and c.execute("""SELECT TOP (1) 1 FROM dbo.T_Unimed_Itens i
            JOIN dbo.T_Unimed_Exames_Vinculo v ON v.IdItem=i.IdItem WHERE i.IdRecebimento=?""",receipt).fetchone():
        conflict('O pedido já tem exame reservado para outro paciente.')
    c.execute('EXEC dbo.Unimed_VincularPaciente @Id=?,@Anterior=?,@Paciente=?,@Usuario=?',receipt,previous,patient,user)
    c.execute("""UPDATE dbo.IntegradorPedido SET paciente_conferido=?,conferido_por=?,conferido_utc=SYSUTCDATETIME()
                 WHERE origem=? AND pedido=?""",patient,user,origin,receipt)
    c.execute('INSERT dbo.IntegradorPedidoConferencia(origem,pedido,paciente,usuario,justificativa) VALUES(?,?,?,?,?)',
              origin,receipt,patient,user,reason or None)


def reservation_doctor(c, crm, default):
    # T_Medicos.CRM é numeric(18,0). O recebimento mantém o texto original.
    digits = str(crm or '').strip().lstrip('0')
    if 0 < len(digits) <= 18 and digits.isascii() and digits.isdecimal():
        match = c.execute("""SELECT MIN(No_Medico) FROM dbo.T_Medicos
            WHERE CRM=? AND No_Medico>0 HAVING COUNT(*)=1""", int(digits)).fetchone()
        if match:
            return match[0]
    if default and c.execute("SELECT 1 FROM dbo.T_Medicos WHERE No_Medico=? AND No_Medico>0", default).fetchone():
        return default
    return 0


def reserve(c, origin, receipt, patient, unit, kind, user, selected=None):
    current,raw,confirmed = order(c,origin,receipt,lock=True)
    if not patient or current!=patient or confirmed!=patient:
        conflict('Confirme o paciente atual antes de reservar o pedido.')
    unit_ok(c,unit)
    one(c.execute("""SELECT 1 FROM dbo.T_Tipos_Exame WITH(HOLDLOCK) WHERE No_Tipo_Exame=? AND Prefixo_Codigo='B'
        AND (No_Tipo_Exame=3 OR Tipo_Geral=(SELECT Tipo_Geral FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=3))""",kind),
        'Selecione um tipo de exame anatomopatológico.')
    cfg = config(c,origin)
    try:
        payment = int(cfg.ORIGEM or '')
    except (ValueError,TypeError):
        payment = 0
    if payment<=0 or not (cfg.PROCEDENCIA or '').strip():
        conflict('Configure a origem de pagamento e a procedência da Unimed em t_config_integracoes.')
    items = c.execute("""SELECT i.item_legado,leg.IdItem FROM dbo.IntegradorPedidoItem i LEFT JOIN dbo.T_Unimed_Itens leg
        ON leg.IdRecebimento=i.pedido AND leg.IdItem=i.item_legado AND leg.CodigoPai=i.codigo_pai AND leg.Codigo=i.codigo
        WHERE i.origem=? AND i.pedido=? ORDER BY i.item_legado""",origin,receipt).fetchall()
    if not items or any(leg!=item for item,leg in items):
        conflict('Itens ausentes ou divergentes no legado. Confira a importação.')
    if c.execute('SELECT COUNT_BIG(*) FROM dbo.T_Unimed_Itens WITH(HOLDLOCK) WHERE IdRecebimento=?',receipt).fetchone()[0]!=len(items):
        conflict('A lista de itens do pedido mudou. Confira a importação.')
    doctor = reservation_doctor(c, json.loads(raw).get('crmSolicitante'), cfg.NO_MEDICO_PADRAO)
    exams = []
    for item,_ in items:
        if selected is not None and item not in selected:
            continue
        state=one(c.execute("SELECT iap_status,iap_conferido,iap_id_exame FROM dbo.IntegradorFilaUnimed WHERE id_origem_int=? AND id_item_pedido=?",
                            origin,item),"Item não localizado.")
        if state.iap_status=="CANCELADO" and selected is None:
            continue
        if state.iap_status or not state.iap_conferido:
            conflict("Confira o paciente da solicitação e a situação dos materiais selecionados.")
        existing = c.execute("""SELECT v.IdExame,COALESCE(e.No_Paciente,a.No_Paciente)
            FROM dbo.T_Unimed_Exames_Vinculo v WITH(UPDLOCK,HOLDLOCK) LEFT JOIN dbo.T_Exames e ON e.Id_Exame=v.IdExame
            LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=v.IdExame WHERE v.IdItem=?""",item).fetchall()
        if existing:
            if len(existing)!=1 or existing[0][1]!=patient:
                conflict('O item tem vínculos legados divergentes. Confira o pedido antes de reservar.')
            exams.append(existing[0][0])
            continue
        c.execute("""EXEC dbo.Unimed_Reservar @Id=?,@Item=?,@Paciente=?,@Quantidade=1,
            @Origem=?,@Procedencia=?,@Medico=?,@Usuario=?""",receipt,item,patient,payment,cfg.PROCEDENCIA,doctor,user)
        while c.nextset():
            pass
        rows = c.execute("""SELECT IdExame FROM dbo.T_Unimed_Exames_Vinculo WHERE IdItem=?""",item).fetchall()
        if len(rows)!=1:
            conflict('Reserva incompleta. O lote foi revertido.')
        exam = rows[0][0]
        if c.execute("""UPDATE dbo.T_Exames SET unidade_reserva=?,No_Tipo_Exame=?,Data_Entrada=NULL
            WHERE Id_Exame=? AND No_Paciente=?; SELECT @@ROWCOUNT""",unit,kind,exam,patient).fetchone()[0]!=1:
            conflict('A ficha do exame não corresponde ao paciente conferido.')
        event(c,origin,item,exam,'RESERVA',unit,user)
        exams.append(exam)
    if not exams:
        conflict("Pedido sem itens disponíveis para reserva.")
    return dict(exames=exams)


def receipt_for_item(c,origin,item):
    return one(c.execute("SELECT pedido FROM dbo.IntegradorPedidoItem WHERE origem=? AND item_legado=?",
                         origin,item),"Item não pertence à origem.")[0]


def unconfirm(c,origin,receipt,patient,user):
    current,_,confirmed=order(c,origin,receipt,lock=True)
    if current!=patient:
        conflict("O paciente mudou. Atualize a solicitação.")
    if confirmed is None:
        return
    states=c.execute("""SELECT iap_id_exame,iap_status FROM dbo.IntegradorFilaUnimed
        WHERE id_origem_int=? AND pedido=?""",origin,receipt).fetchall()
    if not any(row.iap_status is None for row in states) or any(
            row.iap_id_exame or row.iap_status not in (None,"CANCELADO") for row in states):
        conflict("Confira a situação da solicitação. Há material reservado, em entrega ou nenhum material em aberto.")
    c.execute("""UPDATE dbo.IntegradorPedido SET paciente_conferido=NULL,conferido_por=NULL,conferido_utc=NULL
        WHERE origem=? AND pedido=?""",origin,receipt)
    c.execute("""INSERT dbo.IntegradorPedidoConferencia(origem,pedido,paciente,usuario,acao)
        VALUES(?,?,?,?,N'CONFERÊNCIA RETIRADA')""",origin,receipt,patient,user)


def create_patient(c,origin,receipt,body,user):
    current,_,_=order(c,origin,receipt,lock=True)
    if current:
        conflict("O pedido já tem paciente associado. Atualize a fila.")
    if not date(1900,1,1)<=body.nascimento<=date.today():
        conflict("Confira a data de nascimento.")
    name=" ".join(body.nome.split()).title()
    if len(name)<3 or len(name.encode("utf-16-le"))>160:
        conflict("Informe um nome válido de até 80 caracteres.")
    cpf="".join(ch for ch in (body.cpf or "") if ch.isdigit())
    if cpf and (len(cpf)!=11 or len(set(cpf))==1):
        conflict("Confira o CPF informado.")
    patient=paciente_importacao.insert_if_absent(c,name,body.nascimento,body.sexo,cpf,body.celular,user)
    if patient is None:
        conflict("Há cadastro com esse CPF ou com o mesmo nome e nascimento. Selecione o paciente existente.")
    confirm(c,origin,receipt,0,patient,body.justificativa.strip(),user)
    return {"noPaciente":patient}
