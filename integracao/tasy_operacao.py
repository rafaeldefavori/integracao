"""Operações locais nas prescrições do Sepaco. Cada vínculo do Delphi representa um exame."""
from . import operations, paciente_importacao, pacientes
from .db import conflict, event, lock_source, one, records, unit_ok


def header(c,origin,pedido,user):
    rows=c.execute("""SELECT ID,NR_ATENDIMENTO,NM_PACIENTE,DT_NASCIMENTO,NR_CPF,IE_SEXO,DT_RECEBIMENTO
        FROM dbo.T_Tasy_Prescricoes WITH(UPDLOCK,HOLDLOCK) WHERE NR_PRESCRICAO=? ORDER BY ID""",pedido).fetchall()
    if not rows:
        conflict("Prescrição não localizada.")
    if len({(pacientes.normalize(r.NM_PACIENTE or ''),r.DT_NASCIMENTO) for r in rows})!=1:
        conflict("As sequências da prescrição têm pacientes divergentes. Confira os dados no Tasy.")
    r=rows[0]
    c.execute("""IF NOT EXISTS(SELECT 1 FROM dbo.IntegradorPedido WITH(UPDLOCK,HOLDLOCK) WHERE origem=? AND pedido=?)
        INSERT dbo.IntegradorPedido(origem,pedido,atendimento,nome,recebido_utc,importado_por)
        VALUES(?,?,?,?,CONVERT(datetime2,(CAST(? AS datetime2) AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC'),?)""",
        origin,pedido,origin,pedido,r.NR_ATENDIMENTO or 0,(r.NM_PACIENTE or '')[:100],r.DT_RECEBIMENTO,user)
    return r


def auto_patient(c,origin,pedido,user,policy):
    if not any(policy) or c.execute("SELECT 1 FROM dbo.IntegradorPacienteImportacao WHERE origem=? AND pedido=?",origin,pedido).fetchone():
        return
    if c.execute("""SELECT 1 FROM dbo.T_Tasy_Prescricoes WHERE NR_PRESCRICAO=? GROUP BY NR_PRESCRICAO
            HAVING COUNT(DISTINCT ISNULL(LTRIM(RTRIM(NM_PACIENTE)),N'') COLLATE Latin1_General_CI_AI)>1
                OR COUNT(DISTINCT ISNULL(CONVERT(char(8),DT_NASCIMENTO,112),''))>1""",pedido).fetchone():
        paciente_importacao.record(c,origin,pedido,None,False,False,"As sequências têm identificações divergentes. Confira a prescrição no Tasy.",user)
        return
    r=header(c,origin,pedido,user)
    if c.execute("SELECT tasy_paciente FROM dbo.IntegradorPedido WHERE origem=? AND pedido=?",origin,pedido).fetchval():
        return
    data=dict(nm_paciente=r.NM_PACIENTE,dt_nascimento=r.DT_NASCIMENTO,cpf=r.NR_CPF,sexo=r.IE_SEXO)
    if hasattr(data['dt_nascimento'],'hour'):
        data['dt_nascimento']=data['dt_nascimento'].date()
    patient,new,reason=paciente_importacao.identify(c,data,policy[1],user)
    checked=bool(patient and policy[0] and not divergent_exam(c,origin,pedido,patient))
    c.execute('UPDATE dbo.IntegradorPedido SET tasy_paciente=?,paciente_conferido=?,conferido_por=?,conferido_utc=CASE WHEN ?=1 THEN SYSUTCDATETIME() END WHERE origem=? AND pedido=?',
        patient,patient if checked else None,user if checked else None,int(checked),origin,pedido)
    paciente_importacao.record(c,origin,pedido,patient,new,checked,reason,user)


def divergent_exam(c,origin,pedido,patient):
    return c.execute("""SELECT TOP(1) 1 FROM dbo.IntegradorFilaTasy f
        LEFT JOIN dbo.T_Exames e ON e.Id_Exame=f.iap_id_exame LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=f.iap_id_exame
        WHERE f.id_origem_int=? AND f.pedido=? AND f.iap_id_exame IS NOT NULL AND ISNULL(COALESCE(e.No_Paciente,a.No_Paciente),0)<>?""",
        origin,pedido,patient).fetchone()


def confirm(c,origin,pedido,previous,patient,reason,user,checked=True):
    r=header(c,origin,pedido,user)
    current,confirmed=c.execute("SELECT tasy_paciente,paciente_conferido FROM dbo.IntegradorPedido WHERE origem=? AND pedido=?",origin,pedido).fetchone()
    if (current or 0)!=previous:
        conflict("A identificação mudou. Atualize a fila.")
    if not checked and patient!=current:
        conflict("O paciente associado mudou.")
    if not c.execute("SELECT 1 FROM dbo.T_Tasy_Prescricoes WHERE NR_PRESCRICAO=? AND ISNULL(CANCELADO,0)=0",pedido).fetchone():
        conflict("Prescrição cancelada.")
    if checked:
        if divergent_exam(c,origin,pedido,patient):
            conflict("Um exame vinculado pertence a outro paciente ou não possui ficha no IAP.")
        matched=one(c.execute("""SELECT CASE WHEN Nome_Paciente COLLATE Latin1_General_CI_AI=? AND
            CONVERT(date,Data_Nascimento)=CONVERT(date,?) THEN 1 ELSE 0 END FROM dbo.T_Pacientes WHERE No_Paciente=? AND No_Paciente>0""",
            r.NM_PACIENTE,r.DT_NASCIMENTO,patient),"Paciente IAP não localizado.")[0]
        if not matched and not reason.strip() and patient!=current:
            conflict("Justifique a divergência de nome ou nascimento.")
    elif c.execute("SELECT 1 FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND pedido=? AND iap_id_exame IS NOT NULL",origin,pedido).fetchone():
        conflict("Há exame vinculado à prescrição.")
    if current==patient and (confirmed==patient)==checked:
        return
    c.execute("""UPDATE dbo.IntegradorPedido SET tasy_paciente=?,paciente_conferido=?,conferido_por=?,
        conferido_utc=CASE WHEN ?=1 THEN SYSUTCDATETIME() END WHERE origem=? AND pedido=?""",
        patient,patient if checked else None,user if checked else None,int(checked),origin,pedido)
    c.execute("INSERT dbo.IntegradorPedidoConferencia(origem,pedido,paciente,usuario,justificativa,acao) VALUES(?,?,?,?,?,?)",
        origin,pedido,patient,user,reason.strip() or None,None if checked else 'CONFERÊNCIA RETIRADA')


def candidates(c,origin,pedido,query):
    row=one(c.execute("""SELECT TOP(1) p.NM_PACIENTE,p.DT_NASCIMENTO,p.NR_CPF,h.tasy_paciente
        FROM dbo.T_Tasy_Prescricoes p LEFT JOIN dbo.IntegradorPedido h ON h.pedido=p.NR_PRESCRICAO AND h.origem=?
        WHERE p.NR_PRESCRICAO=? ORDER BY p.ID""",origin,pedido),"Prescrição não localizada.")
    return pacientes.candidates(c,*row,query)


def detail(c,origin,pedido):
    from .tasy import FIELDS,xml
    columns=','.join(FIELDS)
    rows=records(c.execute(f"""SELECT {columns},ID,XML_REGISTRO,DT_RECEBIMENTO,USUARIO_RECEBIMENTO,
        CANCELADO,MOTIVO_CANCELAMENTO FROM dbo.T_Tasy_Prescricoes WHERE NR_PRESCRICAO=? ORDER BY NR_SEQUENCIA""",pedido))
    if not rows:
        conflict("Prescrição não localizada.")
    links=records(c.execute("""SELECT sequencia_id,iap_id_exame AS exame,iap_status AS status FROM dbo.IntegradorFilaTasy
        WHERE id_origem_int=? AND pedido=? AND iap_id_exame IS NOT NULL ORDER BY iap_id_exame""",origin,pedido))
    for row in rows:
        raw=row.pop('XML_REGISTRO')
        if raw:
            try:
                for el in xml(raw):
                    row.setdefault(el.tag.split('}')[-1],''.join(el.itertext()))
            except (ValueError,SyntaxError):
                pass
        row['exames']=[v['exame'] for v in links if v['sequencia_id']==row['ID']]
    return rows


def app_lock(c,resource):
    if c.execute("""DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=?,@LockMode='Exclusive',
        @LockOwner='Transaction',@LockTimeout=15000; SELECT @r""",resource).fetchval()<0:
        conflict("Outra operação está em andamento. Atualize a fila.")


def sequence(c,origin,key,patient=None):
    lock_source(c,origin)
    row=one(c.execute("""SELECT TOP(1) sequencia_id,pedido,codigo,vinculo,iap_conferido,
        observacao_pedido AS clinica,exame AS procedimento,nm_medico AS medico,dt_pedido
        FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND sequencia_id=?""",origin,key),"Sequência não localizada.")
    app_lock(c,f"TASY_RESERVA_{row.pedido}_{row.codigo}")
    if c.execute("SELECT CANCELADO FROM dbo.T_Tasy_Prescricoes WITH(UPDLOCK,HOLDLOCK) WHERE ID=?",key).fetchval():
        conflict("Esta sequência está cancelada.")
    if patient is not None:
        header(c,origin,row.pedido,"SISTEMA")
        verified=c.execute("SELECT paciente_conferido FROM dbo.IntegradorPedido WITH(UPDLOCK,HOLDLOCK) WHERE origem=? AND pedido=?",
                           origin,row.pedido).fetchval()
        if not patient or verified!=patient or divergent_exam(c,origin,row.pedido,patient):
            conflict("Confira o paciente e os vínculos da prescrição antes de reservar.")
    return row


def link(c,r,exam,user):
    return c.execute("""INSERT dbo.T_Tasy_Exames_Vinculo(ID_TASY_PRESCRICAO,NR_PRESCRICAO,NR_SEQUENCIA,ID_EXAME,USUARIO_VINCULO,STATUS_ENVIO)
        VALUES(?,?,?,?,?,'PENDENTE'); SELECT CONVERT(bigint,SCOPE_IDENTITY())""",r.sequencia_id,r.pedido,r.codigo,exam,user).fetchval()*2+1


def linked_exams(c,seq):
    rows=c.execute("""SELECT v.ID_EXAME FROM dbo.T_Tasy_Exames_Vinculo v WITH(UPDLOCK,HOLDLOCK)
        WHERE v.ID_TASY_PRESCRICAO=? OR (ISNULL(v.ID_TASY_PRESCRICAO,0)=0 AND v.NR_PRESCRICAO=? AND v.NR_SEQUENCIA=?)""",
        seq.sequencia_id,seq.pedido,seq.codigo).fetchall()
    exams=[x[0].strip() for x in rows]
    if len(set(exams))!=len(exams):
        conflict("Há números repetidos nos vínculos do Delphi.")
    direct=(c.execute("SELECT ID_EXAME FROM dbo.T_Tasy_Prescricoes WHERE ID=?",seq.sequencia_id).fetchval() or '').strip()
    if direct and direct not in exams:
        exams.append(direct)
    return sorted(exams)


def reserve(c,origin,key,patient,unit,kind,total,user):
    r=sequence(c,origin,key,patient)
    unit_ok(c,unit)
    prefix=one(c.execute("""SELECT Prefixo_Codigo FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=? AND Prefixo_Codigo LIKE '[A-Z]'""",kind),
               "Selecione o tipo de exame.")[0].strip()
    existing=linked_exams(c,r)
    if len(existing)>total:
        conflict("O total solicitado é menor que a quantidade já vinculada.")
    if len(existing)==total:
        return sorted(existing)
    yr=c.execute('SELECT YEAR(GETDATE())').fetchval()
    app_lock(c,f'IAP_ID_EXAME_{prefix}{yr%100:02}')
    cfg=c.execute("SELECT ORIGEM,PROCEDENCIA,NO_MEDICO_PADRAO FROM dbo.t_config_integracoes WHERE id_origem_int=?",origin).fetchone()
    doctor=c.execute("""SELECT CASE WHEN COUNT(*)=1 THEN MAX(No_Medico) END FROM dbo.T_Medicos
        WHERE No_Medico>0 AND Nome_Medico COLLATE Latin1_General_CI_AI=?""",r.medico).fetchval()
    if not doctor and cfg[2]:
        doctor=c.execute('SELECT No_Medico FROM dbo.T_Medicos WHERE No_Medico=?',cfg[2]).fetchval()
    try:
        payment=int(cfg[0] or 0)
    except (TypeError,ValueError):
        conflict("Confira a origem de pagamento do Sepaco.")
    # Cada tabela recebe o lote completo antes de devolver o resultado ao ODBC.
    c.execute("""DECLARE @origem int=?,@seq bigint=?,@presc bigint=?,@codigo int=?,@pac int=?,@tipo int=?,
            @med int=?,@pag int=?,@proced nvarchar(255)=?,@unidade int=?,@data datetime2=?,@clinica nvarchar(max)=?,
            @usuario nvarchar(128)=?,@prefixo char(1)=?,@ano smallint=?,@restam int=?;
        DECLARE @nums TABLE(exame nvarchar(9) PRIMARY KEY);
        DECLARE @links TABLE(id bigint,exame nvarchar(9));
        DECLARE @a int,@b int,@n int,@anterior int=0,@exam nvarchar(9);
        WHILE @restam>0
        BEGIN
            SET @a=NULL;
            SET @b=NULL;
            EXEC dbo.Web_Integracao_AlocarFaixa @Prefixo=@prefixo,@Ano=@ano,@Quantidade=@restam,@Inicio=@a OUTPUT,@Fim=@b OUTPUT;
            IF @a IS NULL OR @b IS NULL OR @a<=@anterior OR @b>999999 OR @b-@a+1<>@restam
                THROW 51201,'Faixa de numeracao invalida.',1;
            SET @anterior=@b;
            SET @n=@a;
            WHILE @n<=@b
            BEGIN
                SET @exam=dbo.fn_Web_IAP_FormataIdExame(@prefixo,@ano,@n);
                IF @exam IS NULL THROW 51201,'Numero de exame invalido.',1;
                IF NOT EXISTS(SELECT 1 FROM dbo.T_Exames WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=@exam)
                    AND NOT EXISTS(SELECT 1 FROM dbo.T_Arq_Exames WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=@exam)
                BEGIN
                    INSERT @nums VALUES(@exam);
                    SET @restam=@restam-1;
                END;
                SET @n=@n+1;
            END;
        END;
        INSERT dbo.T_Exames(Id_Exame,No_Paciente,Data_Exame,No_Tipo_Exame,No_Medico,Tipo_Convenio,
            Procedencia,Local_Entrega,unidade_reserva,Data_Entrada,Laudo_Pronto,Laudo_Liberado)
            SELECT exame,@pac,COALESCE(@data,GETDATE()),@tipo,@med,@pag,@proced,'Internet',@unidade,NULL,0,0 FROM @nums;
        INSERT dbo.T_Exames_Anato(Id_Exame,Dados_Clinicos,Id_Relatorio) SELECT exame,@clinica,9 FROM @nums;
        INSERT dbo.T_Tasy_Exames_Vinculo(ID_TASY_PRESCRICAO,NR_PRESCRICAO,NR_SEQUENCIA,ID_EXAME,USUARIO_VINCULO,STATUS_ENVIO)
            OUTPUT inserted.ID,inserted.ID_EXAME INTO @links
            SELECT @seq,@presc,@codigo,exame,@usuario,'PENDENTE' FROM @nums;
        INSERT dbo.IntegradorEvento(origem,item,exame,operacao,unidade,usuario)
            SELECT @origem,id*2+1,exame,'RESERVA',@unidade,@usuario FROM @links;
        SELECT exame FROM @links ORDER BY exame""",origin,key,r.pedido,r.codigo,patient,kind,doctor or 0,payment,cfg[1],unit,
        r.dt_pedido,r.clinica or '',user,prefix,yr,total-len(existing))
    generated=[row[0].strip() for row in c.fetchall()]
    current=linked_exams(c,r)
    if len(current)!=total or set(current)!=set(existing+generated):
        conflict(f"Reserva revertida. Total solicitado: {total}. Vínculos anteriores: {len(existing)}. Novos: {len(generated)}. Vínculos encontrados: {len(current)}.")
    return current


def associate(c,origin,key,exam,patient,reserved,unit,user):
    r=sequence(c,origin,key,patient)
    current=linked_exams(c,r)
    if current:
        if exam in current and c.execute("""SELECT 1 FROM dbo.IntegradorFilaTasy f JOIN dbo.IntegradorExameAssociado a
            ON a.origem=f.id_origem_int AND a.item=f.id_item_pedido AND a.exame=f.iap_id_exame
            WHERE a.origem=? AND f.sequencia_id=? AND a.exame=? AND a.paciente=? AND a.reservado=?""",
            origin,key,exam,patient,reserved).fetchone():
            return
        conflict("A sequência já tem exame vinculado. Atualize a fila.")
    app_lock(c,'IAP_ASSOCIAR_'+exam)
    operations.active_exam(c,exam)
    unit_ok(c,unit)
    choices=operations.available_exams(c,patient,exam,exact=True)
    if len(choices)!=1 or choices[0]['motivo'] or bool(choices[0]['reservado'])!=reserved:
        conflict("Exame indisponível para o paciente ou já vinculado.")
    if reserved:
        # O snapshot recebe a chave definitiva assim que o vínculo é inserido na mesma transação.
        operations.fill_reserved(c,origin,-key,exam,patient,unit,r,False)
    item=link(c,r,exam,user)
    if reserved:
        c.execute("UPDATE dbo.IntegradorExameAssociado SET item=? WHERE origem=? AND item=? AND exame=?",item,origin,-key,exam)
    else:
        c.execute("INSERT dbo.IntegradorExameAssociado(origem,item,exame,paciente,reservado) VALUES(?,?,?,?,0)",origin,item,exam,patient)
    event(c,origin,item,exam,'ASSOCIACAO',unit,user,"Número reservado preenchido." if reserved else "Exame existente do paciente.")


def remove_link(c,origin,item,exam):
    r=one(c.execute("""SELECT sequencia_id,pedido FROM dbo.IntegradorFilaTasy WITH(UPDLOCK,HOLDLOCK)
        WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?""",origin,item,exam),"O vínculo do exame mudou.")
    c.execute("""IF NOT EXISTS(SELECT 1 FROM dbo.IntegradorTasyItemHistorico WHERE origem=? AND item=?)
        INSERT dbo.IntegradorTasyItemHistorico VALUES(?,?,?,?)""",origin,item,origin,item,*r)
    if item%2:
        c.execute("DELETE dbo.T_Tasy_Exames_Vinculo WHERE ID=? AND ID_EXAME=?",item//2,exam)
    c.execute("UPDATE dbo.T_Tasy_Prescricoes SET ID_EXAME=NULL WHERE ID=? AND ID_EXAME=?",r.sequencia_id,exam)
    if c.execute("SELECT COL_LENGTH('dbo.T_Exames','id_tasy_prescricao')").fetchval():
        c.execute("UPDATE dbo.T_Exames SET id_tasy_prescricao=NULL WHERE Id_Exame=? AND id_tasy_prescricao=?",exam,r.sequencia_id)
    return r


def unlink(c,origin,item,exam,reason,user):
    lock_source(c,origin)
    row=c.execute("""SELECT sequencia_id,iap_status,iap_entregue FROM dbo.IntegradorFilaTasy WITH(UPDLOCK,HOLDLOCK)
        WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?""",origin,item,exam).fetchone()
    if not row and c.execute("SELECT 1 FROM dbo.IntegradorEvento WHERE origem=? AND item=? AND exame=? AND operacao='DESASSOCIACAO'",origin,item,exam).fetchone():
        return
    if not row or row[1] or row[2]:
        conflict("O vínculo mudou, foi cancelado ou está em envio.")
    sequence(c,origin,row[0])
    if c.execute("SELECT 1 FROM dbo.IntegradorEnvioSalutem WHERE origem=? AND item=? AND exame=? AND estado IN ('ENVIADO','A_CONFIRMAR')",origin,item,exam).fetchone():
        conflict("Confira a entrega do laudo antes de desassociar.")
    association=c.execute('SELECT reservado FROM dbo.IntegradorExameAssociado WHERE origem=? AND item=? AND exame=?',origin,item,exam).fetchone()
    generated=c.execute("SELECT 1 FROM dbo.IntegradorEvento WHERE origem=? AND item=? AND exame=? AND operacao='RESERVA'",origin,item,exam).fetchone()
    remove_link(c,origin,item,exam)
    if association:
        operations.detach_existing(c,origin,item,exam,reason,user,'tasy',association)
        return
    if generated:
        if c.execute("SELECT 1 FROM dbo.T_Tasy_Prescricoes WHERE ID_EXAME=?",exam).fetchone():
            conflict("O exame ainda está vinculado a outra prescrição no Delphi.")
        operations.active_exam(c,exam)
        if c.execute("SELECT 1 FROM dbo.t_pedidos_ame2 WHERE iap_id_exame=?",exam).fetchone():
            conflict("O exame tem outro vínculo.")
        if not c.execute("""SELECT 1 FROM dbo.T_Tasy_Prescricoes p JOIN dbo.IntegradorPedido h ON h.origem=? AND h.pedido=p.NR_PRESCRICAO
                JOIN dbo.T_Exames e ON e.Id_Exame=? AND e.No_Paciente=h.paciente_conferido
                JOIN dbo.T_Exames_Anato a ON a.Id_Exame=e.Id_Exame
                WHERE p.ID=? AND LTRIM(RTRIM(CONVERT(nvarchar(max),a.Dados_Clinicos))) COLLATE Latin1_General_BIN2=
                    LTRIM(RTRIM(CONCAT(p.DS_MATERIAL_EXAME,CHAR(10),p.DS_DADO_CLINICO,CHAR(10),p.DS_OBSERVACAO))) COLLATE Latin1_General_BIN2""",
                origin,exam,row[0]).fetchone():
            conflict("O paciente ou os dados clínicos mudaram depois da reserva.")
        operations.reset_reserved(c,exam)
    c.execute("UPDATE dbo.IntegradorEtiqueta SET cancelada=SYSUTCDATETIME() WHERE origem=? AND item=? AND confirmada IS NULL",origin,item)
    event(c,origin,item,exam,'DESASSOCIACAO',None,user,reason)


def cancel(c,origin,expected,reason,user):
    lock_source(c,origin)
    sequences={}
    canceled=set()
    for item,exam in expected.items():
        row=c.execute("SELECT sequencia_id,iap_id_exame,iap_status FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND id_item_pedido=?",origin,item).fetchone()
        if row and row.iap_status=="CANCELADO":
            canceled.add(row.sequencia_id)
            continue
        if not row:
            old=c.execute("""SELECT h.sequencia_id FROM dbo.IntegradorTasyItemHistorico h JOIN dbo.T_Tasy_Prescricoes p ON p.ID=h.sequencia_id
                WHERE h.origem=? AND h.item=? AND p.CANCELADO=1""",origin,item).fetchone()
            if not old:
                conflict("A seleção mudou. Atualize a fila.")
            canceled.add(old.sequencia_id)
            continue
        if row[1]!=exam:
            conflict("O exame vinculado mudou.")
        sequences.setdefault(row[0],set()).add(item)
    detached=0
    for key,items in sorted(sequences.items()):
        seq=sequence(c,origin,key)
        current=c.execute("SELECT id_item_pedido,iap_id_exame FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND sequencia_id=?",origin,key).fetchall()
        if {r[0] for r in current}!=items or sorted(r[1].strip() for r in current if r[1])!=linked_exams(c,seq):
            conflict("Para cancelar a sequência, selecione todos os exames vinculados a ela.")
        for item,exam in current:
            if exam:
                unlink(c,origin,item,exam,reason,user)
                detached+=1
        c.execute("""UPDATE dbo.T_Tasy_Prescricoes SET CANCELADO=1,DT_CANCELAMENTO=SYSDATETIME(),
            USUARIO_CANCELAMENTO=?,MOTIVO_CANCELAMENTO=? WHERE ID=?""",user,reason,key)
        c.execute("INSERT dbo.IntegradorPedidoCancelado(origem,item,exame,usuario,motivo) VALUES(?,?,NULL,?,?)",origin,key*2,user,reason)
    return dict(cancelados=len(sequences),jaCancelados=len(canceled),examesDesassociados=detached)


def history(c,origin,item):
    seq=one(c.execute("""SELECT sequencia_id,pedido FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND id_item_pedido=?
        UNION SELECT sequencia_id,pedido FROM dbo.IntegradorTasyItemHistorico WHERE origem=? AND item=?""",origin,item,origin,item),
        "Sequência não localizada.")
    sources="""WITH k AS (SELECT id_item_pedido AS item FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND sequencia_id=?
            UNION SELECT item FROM dbo.IntegradorTasyItemHistorico WHERE origem=? AND sequencia_id=? UNION SELECT CAST(? AS bigint))
        SELECT operacao,exame,unidade,usuario,motivo,data FROM (
            SELECT operacao,exame,unidade,usuario,motivo,em_utc AS data FROM dbo.IntegradorEvento WHERE origem=? AND item IN(SELECT item FROM k)
            UNION ALL SELECT N'CANCELAMENTO',exame,NULL,usuario,motivo,em_utc FROM dbo.IntegradorPedidoCancelado WHERE origem=? AND item IN(SELECT item FROM k)
            UNION ALL SELECT CASE WHEN reimpressao=1 THEN N'REIMPRESSÃO SOLICITADA' ELSE N'ETIQUETA SOLICITADA' END,
                exame,NULL,usuario,motivo_reimpressao,solicitada FROM dbo.IntegradorEtiqueta WHERE origem=? AND item IN(SELECT item FROM k)
            UNION ALL SELECT CASE WHEN reimpressao=1 THEN N'REIMPRESSÃO CONFIRMADA' ELSE N'ETIQUETA CONFIRMADA' END,
                exame,NULL,usuario,motivo_reimpressao,confirmada FROM dbo.IntegradorEtiqueta WHERE origem=? AND item IN(SELECT item FROM k) AND confirmada IS NOT NULL
            UNION ALL SELECT N'SIMULAÇÃO DE ENVIO',exame,NULL,usuario,detalhe,criado FROM dbo.IntegradorEnvioSalutem WHERE origem=? AND item IN(SELECT item FROM k)
            UNION ALL SELECT COALESCE(acao,N'CONFERÊNCIA'),NULL,NULL,usuario,justificativa,em_utc FROM dbo.IntegradorPedidoConferencia WHERE origem=? AND pedido=?
            UNION ALL SELECT N'IDENTIFICAÇÃO NA IMPORTAÇÃO',NULL,NULL,usuario,detalhe,em_utc FROM dbo.IntegradorPacienteImportacao WHERE origem=? AND pedido=?
            UNION ALL SELECT N'IMPORTAÇÃO',NULL,NULL,USUARIO_RECEBIMENTO,NULL,CONVERT(datetime2,(DT_RECEBIMENTO AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC')
                FROM dbo.T_Tasy_Prescricoes WHERE ID=?"""
    args=[origin,seq[0],origin,seq[0],seq[0]*2,*([origin]*5),origin,seq[1],origin,seq[1],seq[0]]
    if c.execute("SELECT OBJECT_ID('dbo.T_Tasy_Envios_Historico','U')").fetchval():
        sources+=""" UNION ALL SELECT N'ENVIO NO DELPHI',NULL,NULL,h.USUARIO_ENVIO,h.STATUS,
            CONVERT(datetime2,(h.DATA_ENVIO AT TIME ZONE 'E. South America Standard Time') AT TIME ZONE 'UTC')
            FROM dbo.T_Tasy_Envios_Historico h JOIN dbo.T_Tasy_Prescricoes p ON p.NR_PRESCRICAO=h.NR_PRESCRICAO AND p.NR_SEQUENCIA=h.NR_SEQUENCIA WHERE p.ID=?"""
        args.append(seq[0])
    return records(c.execute(sources+") h ORDER BY data DESC",*args))
