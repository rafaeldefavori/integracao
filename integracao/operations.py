from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import HTTPException

from . import cadastros_reserva
from . import laudos
from .db import records, conflict, event, lock_source, one, queue_table, tabela_de_vinculo, unit_ok


def reserve(c, origin, items, unit, kind, user):
    unit_ok(c, unit)
    lock_source(c, origin)
    one(c.execute("""SELECT No_Tipo_Exame FROM dbo.T_Tipos_Exame WITH (HOLDLOCK)
        WHERE No_Tipo_Exame=? AND Prefixo_Codigo='B' AND
        (No_Tipo_Exame=3 OR Tipo_Geral=(SELECT Tipo_Geral FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=3))""", kind),
        "Selecione um tipo anatomopatológico com o prefixo B da reserva Salutem.")
    placeholders = ",".join("?" for _ in items)
    query = f"""SELECT id_item_pedido,NULLIF(LTRIM(RTRIM(iap_id_exame)),'')
        FROM dbo.t_pedidos_ame2 WITH (UPDLOCK,HOLDLOCK)
        WHERE id_origem_int=? AND id_item_pedido IN ({placeholders})
          AND (iap_status IS NULL OR iap_status<>N'CANCELADO')"""
    previous = dict(c.execute(query, origin, *items).fetchall())
    if len(previous) != len(items):
        conflict("Um pedido foi cancelado ou não pertence à origem selecionada.")
    root = Element("itens")
    for item in items:
        SubElement(root, "id").text = str(item)
    c.execute("""EXEC dbo.Web_Integracao_ReservarSalutem @IntegracaoId=?, @ItensXml=?, @Usuario=?""",
              origin, tostring(root, encoding="unicode"), user)
    while c.nextset():
        pass
    current = dict(c.execute(query, origin, *items).fetchall())
    if any(not current.get(item) for item in items):
        conflict("Reserva incompleta. O lote foi revertido.")
    new_items = [item for item in items if not previous[item]]
    if new_items:
        slots = ",".join("?" for _ in new_items)
        novos = c.execute(f"""SELECT p.iap_id_exame,p.crm_medico,p.nm_medico,p.convenio,p.integrador_recebido_em,e.No_Medico
            FROM dbo.t_pedidos_ame2 p JOIN dbo.T_Exames e ON e.Id_Exame=p.iap_id_exame
            WHERE p.id_origem_int=? AND p.id_item_pedido IN ({slots})""",origin,*new_items).fetchall()
        if len(novos)!=len(new_items):
            conflict("Um exame reservado não tem ficha ativa. O lote foi revertido.")
        for exam,crm,nome,plano,entrada,padrao in novos:
            doctor=cadastros_reserva.medico(c,crm,nome,padrao)
            convenio=cadastros_reserva.convenio(c,plano)
            c.execute("""UPDATE dbo.T_Exames SET unidade_reserva=?,No_Tipo_Exame=?,Data_Entrada=?,
                No_Medico=?,No_Convenio=COALESCE(NULLIF(CAST(? AS int),0),No_Convenio) WHERE Id_Exame=?""",unit,kind,entrada,doctor,convenio or 0,exam)
        c.execute(f"""INSERT dbo.IntegradorEvento(origem,item,exame,operacao,unidade,usuario)
            SELECT id_origem_int,id_item_pedido,LTRIM(RTRIM(iap_id_exame)),'RESERVA',?,?
            FROM dbo.t_pedidos_ame2 WHERE id_origem_int=? AND id_item_pedido IN ({slots})""",
            unit, user, origin, *new_items)
    return [{"item": str(item), "exame": current[item]} for item in items]


def order_for_update(c, origin, item, mv=False):
    lock_source(c, origin)
    table=queue_table(mv)
    return one(c.execute(f"""SELECT NULLIF(LTRIM(RTRIM(iap_id_exame)),''),
        ISNULL(iap_entregue,0),iap_status,iap_data_entrega
        FROM {table} WITH (UPDLOCK,HOLDLOCK)
        WHERE id_origem_int=? AND id_item_pedido=?""", origin, item), "Pedido não localizado.")


def active_exam(c, exam):
    if c.execute("SELECT 1 FROM dbo.T_Arq_Exames WITH (UPDLOCK,HOLDLOCK) WHERE Id_Exame=?", exam).fetchone():
        conflict("O exame está arquivado.")
    return one(c.execute("""SELECT unidade_reserva, unidade_entrada, unidade_execucao,
        Laudo_Pronto, Laudo_Liberado, Data_Saida FROM dbo.T_Exames WITH (UPDLOCK,HOLDLOCK)
        WHERE Id_Exame=?""", exam), "Exame ativo não localizado.")


def check_order(row, exam):
    if row[0] != exam:
        conflict("O vínculo mudou. Atualize a lista.")
    if row[1] or row[2] is not None or row[3] is not None:
        conflict("O pedido já está em envio ou foi entregue.")


def register_unit(c, origin, item, exam, stage, unit, previous, user, mv=False):
    check_order(order_for_update(c, origin, item,mv), exam)
    r = active_exam(c, exam)
    unit_ok(c, unit)
    if r[3] or r[4] or r[5]:
        conflict("O exame já possui laudo pronto, liberado ou saída registrada.")
    pos = 1 if stage == "entrada" else 2
    if r[pos] == unit:
        return
    if r[pos] != previous:
        conflict("A unidade foi alterada por outro operador. Atualize a lista.")
    if stage == "execucao" and r[1] is None:
        conflict("Registre a entrada do material antes da execução.")
    if stage == "entrada":
        c.execute("""UPDATE dbo.T_Exames SET unidade_entrada=?,Data_Entrada=COALESCE(Data_Entrada,GETDATE())
                     WHERE Id_Exame=?""", unit, exam)
    else:
        c.execute("UPDATE dbo.T_Exames SET unidade_execucao=? WHERE Id_Exame=?", unit, exam)
    event(c, origin, item, exam, stage.upper(), unit, user)


def guard_clinical(c, exam):
    # Bloqueia outras associações e material/laudos já em andamento; não remove trabalho clínico.
    blockers = [
        ("dbo.T_Tasy_Exames_Vinculo", "ID_EXAME", "Há um vínculo Tasy."),
        ("dbo.IntegradorMaterialManual","exame","Há um vínculo com uma requisição online."),
        ("dbo.IntegradorSabinItem","exame_iap","Há um vínculo Albert Sabin."),
        ("dbo.T_Unimed_Exames_Vinculo", "IdExame", "Há um vínculo Unimed."),
        ("dbo.T_Blocos", "ID_EXAME", "Há blocos cadastrados."),
        ("dbo.t_documentos", "id_exame", "Há documentos anexados."),
        ("dbo.T_Exames_Cito", "Id_Exame", "Há registro técnico de citologia."),
        ("dbo.T_Solicitacoes", "id_exame", "Há procedimentos solicitados."),
    ]
    for table, col, message in blockers:
        if table in ("dbo.T_Tasy_Exames_Vinculo", "dbo.IntegradorMaterialManual", "dbo.IntegradorSabinItem",
                     "dbo.T_Unimed_Exames_Vinculo") and not tabela_de_vinculo(c, table):
            continue
        if c.execute(f"SELECT TOP (1) 1 FROM {table} WITH (UPDLOCK,HOLDLOCK) WHERE {col}=?", exam).fetchone():
            conflict(message)
    if c.execute("SELECT OBJECT_ID(N'dbo.T_Fatura_Exames',N'U')").fetchone()[0] is not None:
        if c.execute("""SELECT TOP (1) 1 FROM dbo.T_Fatura_Exames WITH (UPDLOCK,HOLDLOCK)
            WHERE id_exame=?""",exam).fetchone():
            conflict("O exame já consta no faturamento.")
    if c.execute("""SELECT 1 FROM dbo.T_Exames WITH (UPDLOCK,HOLDLOCK) WHERE Id_Exame=? AND (
      Laudo_Pronto=1 OR Laudo_Liberado=1 OR Laudo_Impresso=1 OR Data_Saida IS NOT NULL
      OR Laudo_assinado_1=1 OR Laudo_assinado_2=1 OR Assinatura_elet_1=1 OR Assinatura_elet_2=1
      OR laudo_assinado_citotecnico_1=1 OR laudo_assinado_citotecnico_2=1 OR publicado=1
      OR publicado_paciente=1 OR unidade_execucao IS NOT NULL OR data_entrega IS NOT NULL
      OR Imuno_pronto=1 OR Imuno_liberado=1 OR Imuno_assinado=1 OR Imuno_impresso=1
      OR Imuno_assinatura_elet=1 OR Imuno_conferido=1 OR data_hora_macro IS NOT NULL
      OR usuario_macro IS NOT NULL OR NULLIF(id_scanner,'') IS NOT NULL OR ISNULL(id_mapa_coleta,0)<>0
      OR ISNULL(id_baixa,0)<>0 OR NULLIF(fatura_iap,'') IS NOT NULL
      OR NULLIF(fatura_fonte_pagadora,'') IS NOT NULL OR ISNULL(Valor,0)<>0
      OR conf1=1 OR conf2=1 OR preconf=1 OR arquivo IS NOT NULL
      OR NULLIF(Nome_arquivo,'') IS NOT NULL OR NULLIF(nome_completo_arquivo,'') IS NOT NULL)""", exam).fetchone():
        conflict("Exame com execução, documento, faturamento ou laudo iniciado.")
    clinical = ("Exame_Macro","Exame_Macro_RT","Exame_Macro_Mask","Exame_Micro","Exame_Micro_RT",
                "Exame_Micro_Mask","Diagnostico","Diagnostico_RT","Diagnostico_Mask",
                "Diagnostico_imuno","Diagnostico_imuno_RT","Diagnostico_imuno_mask",
                "Conclusao_imuno","Conclusao_imuno_RT","Conclusao_imuno_mask","Qualidade_Material")
    protected = " OR ".join(f"DATALENGTH({col})>0" for col in clinical)
    if c.execute(f"""SELECT 1 FROM dbo.T_Exames_Anato WITH (UPDLOCK,HOLDLOCK) WHERE Id_Exame=?
        AND ({protected} OR ISNULL(No_Patologista,0)<>0 OR ISNULL(No_Patologista2,0)<>0
        OR ISNULL(imuno_no_patologista,0)<>0 OR ISNULL(imuno_no_patologista_conf,0)<>0
        OR NULLIF(No_Topografia,'') IS NOT NULL)""", exam).fetchone():
        conflict("Há conteúdo técnico ou patologista atribuído ao exame.")


def validate_reserved(c, *, reset_doctor=False):
    cadastros=[("T_Pacientes", "No_Paciente", "Nome_Paciente", "paciente")]
    if reset_doctor:
        cadastros.append(("T_Medicos", "No_Medico", "Nome_Medico", "médico"))
    for table, key, name, label in cadastros:
        row = c.execute(f"SELECT {name} FROM dbo.{table} WITH (HOLDLOCK) WHERE {key}=0").fetchone()
        if not row or not cadastros_reserva.nome_reservado(row[0], medico=(table == "T_Medicos")):
            conflict(f"Confira o marcador de reserva no cadastro de {label} 0.")


def association_order(c,origin,item,patient,mv):
    table=queue_table(mv)
    row=one(c.execute(f"""SELECT p.iap_id_exame AS exame,p.iap_entregue,p.iap_status,p.iap_data_entrega,
        p.iap_conferido AS conferido,COALESCE(v.NoPaciente,CASE WHEN ident.total=1 THEN ident.NoPaciente END) AS paciente,
        CONVERT(nvarchar(max),p.observacao_pedido) AS clinica,p.exame AS procedimento,p.nm_medico AS medico
        FROM {table} p """+laudos.patient_joins(mv)+"""
        WHERE p.id_origem_int=? AND p.id_item_pedido=?""",origin,item),"Item não localizado nesta origem.")
    if row[1] or row[2] is not None or row[3] is not None:
        conflict("Este item está cancelado, em envio ou já foi entregue.")
    if not row.conferido or row.paciente!=patient or not patient:
        conflict("Confira o paciente atual do item antes de associar o exame.")
    return row


def lock_association_exam(c,exam,patient,reserved):
    archive=c.execute("SELECT No_Paciente FROM dbo.T_Arq_Exames WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=?",exam).fetchone()
    active=c.execute("SELECT No_Paciente FROM dbo.T_Exames WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=?",exam).fetchone()
    if archive and active:conflict("O número consta nas fichas ativas e arquivadas. Confira o cadastro.")
    if archive and reserved:conflict("Não é possível preencher uma ficha reservada arquivada.")
    row=active or archive
    if not row or row[0]!=(0 if reserved else patient):conflict("O exame não está disponível para o paciente conferido.")

def available_exams(c,patient,search,before=None,exact=False):
    # A pesquisa numérica abrange os prefixos do próprio paciente. A ficha 0 exige código completo.
    where=["(e.No_Paciente=? OR (e.No_Paciente=0 AND e.Id_Exame=?))",
           "LEN(e.Id_Exame) IN (8,9) AND e.Id_Exame LIKE '[A-Z]%' AND SUBSTRING(RTRIM(e.Id_Exame),2,9) NOT LIKE '%[^0-9]%'"]
    params=[patient,search]
    if search:
        if exact and not search.isdigit():
            where.append("e.Id_Exame=?")
            params.append(search)
        else:
            where.append("RTRIM(e.Id_Exame) LIKE ?" if exact else "e.Id_Exame LIKE ?")
            params.append(("[A-Z]" if search.isdigit() else "")+search+("" if exact else "%"))
    if before:
        where.append("e.Id_Exame<?")
        params.append(before)
    checks=["WHEN e.No_Paciente=0 AND e.Data_Saida IS NOT NULL THEN N'A ficha reservada já tem data de saída.'"]
    for table,col,reason in (
            ("t_pedidos_ame2","iap_id_exame","O exame já está vinculado a um pedido Salutem."),
            ("T_Tasy_Exames_Vinculo","Id_Exame","O exame já está vinculado a uma prescrição Tasy."),
            ("IntegradorMaterialManual","exame","Exame vinculado a uma requisição online."),
            ("IntegradorSabinItem","exame_iap","O exame já está vinculado ao Albert Sabin."),
            ("T_Unimed_Exames_Vinculo","IdExame","O exame já está vinculado a um material Unimed."),
            ("IntegradorExameAssociado","exame","O exame já está associado a outro item.")):
        if not tabela_de_vinculo(c, "dbo." + table):
            continue
        checks.append(f"WHEN EXISTS(SELECT 1 FROM dbo.{table} l WHERE l.{col}=e.Id_Exame) THEN N'{reason}'")
    if c.execute("SELECT COL_LENGTH('dbo.T_Tasy_Prescricoes','ID_EXAME')").fetchval() is not None:
        checks.append("WHEN EXISTS(SELECT 1 FROM dbo.T_Tasy_Prescricoes WHERE ID_EXAME=e.Id_Exame) THEN N'O exame já está vinculado ao Tasy.'")
    metadata={(r[0].lower(),r[1].lower()) for r in c.execute("""SELECT OBJECT_NAME(object_id),name FROM sys.columns
        WHERE object_id IN (OBJECT_ID('dbo.T_Exames'),OBJECT_ID('dbo.T_Arq_Exames'))""")}
    branches=[]
    for table,arch,other in [('T_Exames',0,'T_Arq_Exames'),('T_Arq_Exames',1,'T_Exames')]:
        cols=['Id_Exame','No_Paciente','Data_Saida','Data_Exame','No_Tipo_Exame','No_Medico','id_tasy_prescricao']
        select=','.join('x.'+n if (table.lower(),n.lower()) in metadata else 'NULL AS '+n for n in cols)
        branches.append(f"SELECT {select},{arch} arquivado FROM dbo.{table} x WHERE "+
            ("x.No_Paciente>0 AND " if arch else "")+f"NOT EXISTS(SELECT 1 FROM dbo.{other} d WHERE d.Id_Exame=x.Id_Exame)")
    source="("+" UNION ALL ".join(branches)+")"
    checks.append("""WHEN COALESCE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(128),e.id_tasy_prescricao))),''),'0')<>'0'
            THEN N'O exame já está vinculado a uma prescrição Tasy.'""")
    if not exact:
        where.append("situacao.motivo IS NULL")
    return records(c.execute(f"""SELECT TOP (31) UPPER(RTRIM(e.Id_Exame)) AS exame,e.Data_Exame AS data,CONVERT(date,e.Data_Saida) AS dataSaida,
        t.Nome_Tipo_Exame AS tipo,m.Nome_Medico AS medico,CASE WHEN e.No_Paciente=0 THEN 1 ELSE 0 END AS reservado,
        e.arquivado,situacao.motivo FROM {source} e LEFT JOIN dbo.T_Tipos_Exame t ON t.No_Tipo_Exame=e.No_Tipo_Exame
        LEFT JOIN dbo.T_Medicos m ON m.No_Medico=e.No_Medico
        CROSS APPLY (SELECT CASE {' '.join(checks)} END AS motivo) situacao
        WHERE {' AND '.join(where)} ORDER BY e.Id_Exame DESC""",*params))


def fill_reserved(c,origin,item,exam,patient,unit,order,mv):
    validate_reserved(c)
    guard_clinical(c,exam)
    original=c.execute("""SELECT CONVERT(nvarchar(max),Dados_Clinicos) FROM dbo.T_Exames_Anato
        WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=?""",exam).fetchone()
    if original and (original[0] or "").strip():
        conflict("A ficha reservada contém dados clínicos. Confira a ficha antes de preencher.")
    if not original and not c.execute("""SELECT 1 FROM dbo.T_Exames e JOIN dbo.T_Tipos_Exame t
        ON t.No_Tipo_Exame=e.No_Tipo_Exame WHERE e.Id_Exame=? AND t.Prefixo_Codigo='B' AND
        (t.No_Tipo_Exame=3 OR t.Tipo_Geral=(SELECT Tipo_Geral FROM dbo.T_Tipos_Exame WHERE No_Tipo_Exame=3))""",exam).fetchone():
        conflict("Esta ficha reservada não possui o modelo anatomopatológico utilizado pela integração.")
    config=one(c.execute("SELECT ORIGEM,PROCEDENCIA,NO_MEDICO_PADRAO FROM dbo.t_config_integracoes WHERE id_origem_int=?",origin),
               "Configuração da origem não localizada.")
    try:
        payment=int(config[0] or 0)
    except ValueError:
        conflict("Confira a origem de pagamento configurada.")
    if mv:
        doctor=c.execute("SELECT No_Medico FROM dbo.T_Medicos WITH(HOLDLOCK) WHERE No_Medico=? AND No_Medico>0",config[2]).fetchval()
    else:
        doctor=c.execute("""SELECT CASE WHEN COUNT(*)=1 THEN MAX(No_Medico) END FROM dbo.T_Medicos WITH(HOLDLOCK)
            WHERE No_Medico>0 AND LTRIM(RTRIM(Nome_Medico)) COLLATE Latin1_General_CI_AI=LTRIM(RTRIM(?))""",order.medico).fetchval()
    if payment and not c.execute("SELECT 1 FROM dbo.T_Origens_Pagto WHERE Id_Origem_Pagto=?",payment).fetchone():
        conflict("A origem de pagamento configurada não está cadastrada no IAP.")
    clinical="\n".join(v for v in (order.procedimento if mv else None,order.clinica) if v) or None
    c.execute("""DECLARE @paciente int=?,@medico int=?,@pagamento int=?,@procedencia nvarchar(255)=?,
        @unidade int=?,@origem int=?,@item bigint=?,@antes nvarchar(max)=?,@clinica nvarchar(max)=?,@exame nvarchar(9)=?;
        DECLARE @snapshot TABLE
            (origem int,item bigint,exame nvarchar(9),paciente int,reservado bit,medico int,convenio int,
            procedencia nvarchar(max),entrega nvarchar(max),reserva int,entrada int,data_entrada datetime,
            antes nvarchar(max),clinica nvarchar(max));
        UPDATE dbo.T_Exames SET No_Paciente=@paciente,No_Medico=COALESCE(NULLIF(No_Medico,0),@medico,0),
            Tipo_Convenio=COALESCE(@pagamento,Tipo_Convenio),Procedencia=COALESCE(@procedencia,Procedencia),
            Local_Entrega=N'Internet',unidade_reserva=COALESCE(unidade_reserva,@unidade)
        OUTPUT @origem,@item,inserted.Id_Exame,inserted.No_Paciente,1,deleted.No_Medico,deleted.Tipo_Convenio,
            deleted.Procedencia,deleted.Local_Entrega,deleted.unidade_reserva,deleted.unidade_entrada,
            deleted.Data_Entrada,@antes,@clinica INTO @snapshot
        WHERE Id_Exame=@exame AND No_Paciente=0;
        IF @@ROWCOUNT=1 INSERT dbo.IntegradorExameAssociado(origem,item,exame,paciente,reservado,medico_antes,
            convenio_antes,procedencia_antes,entrega_antes,reserva_antes,entrada_antes,data_entrada_antes,clinica_antes,clinica_gravada)
            SELECT * FROM @snapshot;
        SELECT COUNT(*) FROM @snapshot""",patient,doctor,payment or None,config[1] or None,unit,origin,item,
        original[0] if original else None,clinical,exam)
    if c.fetchval()!=1:
        conflict("A ficha reservada mudou. Atualize a pesquisa.")
    if original:
        c.execute("UPDATE dbo.T_Exames_Anato SET Dados_Clinicos=CAST(? AS nvarchar(max)) WHERE Id_Exame=?",clinical,exam)
    else:
        c.execute("INSERT dbo.T_Exames_Anato(Id_Exame,Dados_Clinicos,Id_Relatorio) VALUES(?,CAST(? AS nvarchar(max)),9)",exam,clinical)


def associate(c,origin,item,exam,patient,reserved,unit,user,mv):
    lock_source(c,origin)
    if c.execute("""DECLARE @r int; EXEC @r=sys.sp_getapplock @Resource=?,@LockMode='Exclusive',
        @LockOwner='Transaction',@LockTimeout=15000; SELECT @r""","IAP_ASSOCIAR_"+exam).fetchval()<0:
        conflict("O exame está em uso. Atualize a lista.")
    order_for_update(c,origin,item,mv)
    order=association_order(c,origin,item,patient,mv)
    if (order.exame or "").strip():
        if order.exame.strip()==exam and c.execute("""SELECT 1 FROM dbo.IntegradorExameAssociado a
            WHERE EXISTS(SELECT 1 FROM dbo.T_Exames e WHERE e.Id_Exame=a.exame AND e.No_Paciente=a.paciente UNION ALL
                SELECT 1 FROM dbo.T_Arq_Exames e WHERE e.Id_Exame=a.exame AND e.No_Paciente=a.paciente)
            AND a.origem=? AND a.item=? AND a.exame=? AND a.paciente=? AND a.reservado=?""",
            origin,item,exam,patient,reserved).fetchone():
            return
        conflict("O item já tem um exame associado.")
    lock_association_exam(c,exam,patient,reserved)
    choices=available_exams(c,patient,exam,exact=True)
    if choices and choices[0]["motivo"]:
        conflict(choices[0]["motivo"])
    if not choices or bool(choices[0]["reservado"])!=reserved:
        conflict("O exame não está mais disponível para este paciente e item. Atualize a pesquisa.")
    unit_ok(c,unit)
    if reserved:
        fill_reserved(c,origin,item,exam,patient,unit,order,mv)
    else:
        c.execute("""INSERT dbo.IntegradorExameAssociado(origem,item,exame,paciente,reservado) VALUES(?,?,?,?,0)""",
                  origin,item,exam,patient)
    if mv=="manual":
        from .requisicao import refresh_exam
        pedido=one(c.execute("UPDATE dbo.IntegradorMaterialManual SET exame=? OUTPUT inserted.pedido WHERE item=? AND ativo=1 AND exame IS NULL",exam,item),"O vínculo mudou.")[0]
        refresh_exam(c,pedido)
        if reserved:
            c.execute("""UPDATE e SET Tipo_Convenio=r.origem_pagto,Procedencia=r.procedencia FROM dbo.T_Exames e
                JOIN dbo.IntegradorReq r ON r.id=? WHERE e.Id_Exame=?""",pedido,exam)
    elif mv=="sabin":
        one(c.execute("UPDATE dbo.IntegradorSabinItem SET exame_iap=? OUTPUT inserted.item WHERE origem=? AND item=? AND exame_iap IS NULL",exam,origin,item),"O vínculo mudou. Atualize a lista.")
    elif mv:
        c.execute("INSERT dbo.T_Unimed_Exames_Vinculo(IdExame,IdItem,Usuario) VALUES(?,?,?)",exam,item,user)
    else:
        c.execute("UPDATE dbo.t_pedidos_ame2 SET iap_id_exame=? WHERE id_origem_int=? AND id_item_pedido=?",exam,origin,item)
    event(c,origin,item,exam,"ASSOCIACAO",unit,user,"Número reservado preenchido." if reserved else "Exame existente do paciente.")


def clear_manual(c,item,exam):
    from .requisicao import refresh_exam
    pedido=one(c.execute("UPDATE dbo.IntegradorMaterialManual SET exame=NULL OUTPUT inserted.pedido WHERE item=? AND exame=?",item,exam),"Vínculo alterado.")[0]
    refresh_exam(c,pedido)

def detach_existing(c,origin,item,exam,reason,user,mv,association):
    if mv is not True and c.execute("""SELECT 1 FROM dbo.IntegradorEnvioSalutem WHERE origem=? AND item=? AND exame=?
        AND estado IN ('ENVIADO','A_CONFIRMAR')""",origin,item,exam).fetchone():
        conflict("Confira a entrega do laudo antes de desassociar.")
    if mv=="manual":
        clear_manual(c,item,exam)
    elif mv=="sabin":
        c.execute("UPDATE dbo.IntegradorSabinItem SET exame_iap=NULL WHERE origem=? AND item=? AND exame_iap=?",origin,item,exam)
    elif mv is True:
        c.execute("DELETE dbo.T_Unimed_Exames_Vinculo WHERE IdItem=? AND IdExame=?",item,exam)
    elif not mv:
        c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_id_exame=NULL,iap_conferido=0,iap_resp_conferencia=NULL,
                  iap_data_conf=NULL WHERE id_origem_int=? AND id_item_pedido=?""",origin,item)
    if association.reservado:
        active_exam(c,exam)
        guard_clinical(c,exam)
        if c.execute("SELECT 1 FROM dbo.t_pedidos_ame2 WITH(UPDLOCK,HOLDLOCK) WHERE iap_id_exame=?",exam).fetchone():
            conflict("A ficha reservada possui outro vínculo ativo.")
        validate_reserved(c)
        c.execute("""UPDATE e SET No_Paciente=0,No_Medico=a.medico_antes,Tipo_Convenio=a.convenio_antes,
            Procedencia=a.procedencia_antes,Local_Entrega=a.entrega_antes,unidade_reserva=a.reserva_antes,
            unidade_entrada=a.entrada_antes,Data_Entrada=a.data_entrada_antes FROM dbo.T_Exames e
            JOIN dbo.IntegradorExameAssociado a ON a.exame=e.Id_Exame AND a.paciente=e.No_Paciente
            WHERE a.origem=? AND a.item=? AND a.exame=?; SELECT @@ROWCOUNT""",origin,item,exam)
        if c.fetchval()!=1:
            conflict("A identificação da ficha mudou. Confira o exame.")
        c.execute("""UPDATE e SET Dados_Clinicos=a.clinica_antes FROM dbo.T_Exames_Anato e
            JOIN dbo.IntegradorExameAssociado a ON a.exame=e.Id_Exame WHERE a.origem=? AND a.item=?
            AND ISNULL(CONVERT(nvarchar(max),e.Dados_Clinicos),N'') COLLATE Latin1_General_BIN2
                =ISNULL(a.clinica_gravada,N'') COLLATE Latin1_General_BIN2; SELECT @@ROWCOUNT""",origin,item)
        if c.fetchval()!=1:
            conflict("Os dados clínicos foram alterados depois da associação. Confira o exame.")
    c.execute("DELETE dbo.IntegradorExameAssociado WHERE origem=? AND item=? AND exame=?",origin,item,exam)
    c.execute("""UPDATE dbo.IntegradorEtiqueta SET cancelada=SYSUTCDATETIME() WHERE origem=?
        AND item=? AND exame=? AND confirmada IS NULL AND cancelada IS NULL""",origin,item,exam)
    event(c,origin,item,exam,"DESASSOCIACAO",None,user,reason)


def reset_reserved(c,exam):
    guard_clinical(c, exam)
    validate_reserved(c,reset_doctor=True)
    c.execute("""UPDATE dbo.T_Exames SET No_Paciente=0,No_Medico=0,No_Convenio=NULL,
        Procedencia=NULL,Local_Entrega=NULL,Data_Entrada=NULL,unidade_entrada=NULL,unidade_execucao=NULL,
        codigo_convenio=NULL,id_fonte_pagadora=NULL,fonte_pagadora=NULL,
        senha_temp=NULL,data_exp=NULL,obs_internet=NULL,obs_fat=NULL,
        conf1_obs=NULL,conf2_obs=NULL,preconf_obs=NULL,conf1_obs_medico=NULL,conf2_obs_medico=NULL,
        data_saida_obs=NULL,urgente=0 WHERE Id_Exame=?""", exam)
    c.execute("UPDATE dbo.T_Exames_Anato SET Dados_Clinicos=NULL WHERE Id_Exame=?", exam)


def unlink(c, origin, item, exam, reason, user, mv=False):
    order = order_for_update(c, origin, item,mv)
    if order[0] is None and c.execute("""SELECT 1 FROM dbo.IntegradorEvento WHERE origem=? AND item=?
        AND exame=? AND operacao='DESASSOCIACAO'""", origin, item, exam).fetchone():
        return
    check_order(order, exam)
    if mv is True and c.execute("""SELECT 1 FROM dbo.IntegradorEnvioSalutem WITH (UPDLOCK,HOLDLOCK)
            WHERE origem=? AND item=? AND exame=? AND simulado=0 AND estado IN ('ENVIADO','A_CONFIRMAR')""",
            origin,item,exam).fetchone():
        conflict("Confira a entrega real do laudo na Unimed antes de desassociar.")
    if mv=="manual" and c.execute("SELECT 1 FROM dbo.IntegradorDocDestino WITH(UPDLOCK,HOLDLOCK) WHERE exame=?",exam).fetchone():
        conflict("O exame já possui documentos oficiais da requisição.")
    association=c.execute("""SELECT reservado FROM dbo.IntegradorExameAssociado WITH(UPDLOCK,HOLDLOCK)
        WHERE origem=? AND item=? AND exame=?""",origin,item,exam).fetchone()
    if association:
        return detach_existing(c,origin,item,exam,reason,user,mv,association)
    active_exam(c, exam)
    if mv:
        proof=c.execute(f"""SELECT 1 FROM {queue_table(mv)} p
            JOIN dbo.T_Exames e ON e.Id_Exame=p.iap_id_exame AND e.No_Paciente=p.vinculo
            JOIN dbo.T_Exames_Anato a ON a.Id_Exame=e.Id_Exame
            WHERE p.id_origem_int=? AND p.id_item_pedido=? AND p.iap_id_exame=? AND p.vinculo>0
              AND EXISTS(SELECT 1 FROM dbo.IntegradorEvento ev WHERE ev.origem=p.id_origem_int
                AND ev.item=p.id_item_pedido AND ev.exame=e.Id_Exame AND ev.operacao='RESERVA')
              AND NOT EXISTS(SELECT 1 FROM dbo.t_pedidos_ame2 WITH(UPDLOCK,HOLDLOCK) WHERE iap_id_exame=e.Id_Exame)""",
                        origin,item,exam).fetchone()
        if proof and mv=="manual":
            from .requisicao import json
            r=c.execute("SELECT r.dados,m.descricao FROM dbo.IntegradorReq r JOIN dbo.IntegradorMaterialManual m ON m.pedido=r.id WHERE r.origem=? AND m.item=? AND m.exame=?",origin,item,exam).fetchone()
            f=json.loads(r[0])
            clinical="\n".join(x for x in [r[1],f['clinica'],*(f'{k}: {v}' for k,v in f['dados'].items() if v)] if x)
            if c.execute("SELECT CONVERT(nvarchar(max),Dados_Clinicos) FROM dbo.T_Exames_Anato WHERE Id_Exame=?",exam).fetchval()!=clinical:
                conflict("Os dados clínicos foram alterados.")
            clear_manual(c,item,exam)
        elif proof and mv=="sabin":
            if not c.execute("""SELECT 1 FROM dbo.IntegradorFilaSabin f JOIN dbo.T_Exames_Anato a ON a.Id_Exame=f.iap_id_exame
                WHERE f.id_origem_int=? AND f.id_item_pedido=? AND ISNULL(CONVERT(nvarchar(max),a.Dados_Clinicos),N'') COLLATE Latin1_General_BIN2=
                      ISNULL(f.observacao_pedido,N'') COLLATE Latin1_General_BIN2""",origin,item).fetchone():
                conflict("Os dados clínicos foram alterados. Confira antes de desassociar.")
            c.execute("UPDATE dbo.IntegradorSabinItem SET exame_iap=NULL WHERE origem=? AND item=? AND exame_iap=?",origin,item,exam)
        elif proof:
            # A transação restaura o vínculo se qualquer verificação clínica falhar.
            c.execute("DELETE dbo.T_Unimed_Exames_Vinculo WHERE IdItem=? AND IdExame=?",item,exam)
    else:
        if c.execute("""SELECT COUNT_BIG(*) FROM dbo.t_pedidos_ame2 WITH (UPDLOCK,HOLDLOCK)
            WHERE LTRIM(RTRIM(iap_id_exame))=?""", exam).fetchone()[0] != 1:
            conflict("Este exame está associado a mais de um pedido. A limpeza afetaria o outro vínculo.")
        # O Delphi antigo não gerava a auditoria web. Para identificar a sua
        # reserva, confira a ficha com o pedido e o cadastro IAP no próprio banco.
        proof = c.execute("""SELECT 1 FROM dbo.t_pedidos_ame2 p WITH (HOLDLOCK)
            JOIN dbo.T_Exames e WITH (UPDLOCK,HOLDLOCK) ON e.Id_Exame=p.iap_id_exame
            JOIN dbo.T_Pacientes pac WITH (HOLDLOCK) ON pac.No_Paciente=e.No_Paciente
            JOIN dbo.T_Exames_Anato a WITH (UPDLOCK,HOLDLOCK) ON a.Id_Exame=e.Id_Exame
            LEFT JOIN dbo.Web_Salutem_PacienteVinculo v WITH (HOLDLOCK)
              ON v.IntegracaoId=p.id_origem_int AND v.IdItemPedido=p.id_item_pedido
            WHERE p.id_origem_int=? AND p.id_item_pedido=? AND e.Id_Exame=?
              AND (v.NoPaciente=e.No_Paciente OR (v.NoPaciente IS NULL AND
                LTRIM(RTRIM(pac.Nome_Paciente)) COLLATE Latin1_General_CI_AI =
                  LTRIM(RTRIM(p.nm_paciente)) COLLATE Latin1_General_CI_AI
                AND CONVERT(date,pac.Data_Nascimento)=CONVERT(date,p.dt_nascimento)))
              AND (EXISTS (SELECT 1 FROM dbo.Web_Integracao_Salutem_Auditoria
                  WHERE IntegracaoId=p.id_origem_int AND IdItemPedido=p.id_item_pedido
                    AND IdExame=e.Id_Exame AND Operacao='RESERVA')
                OR (e.No_Tipo_Exame=3 AND e.Local_Entrega=N'Internet' AND a.Id_Relatorio=9
                  AND CONVERT(date,e.Data_Exame)=p.dt_pedido AND e.Id_Exame LIKE 'B%'
                  AND ISNULL(CONVERT(nvarchar(max),a.Dados_Clinicos),N'') COLLATE Latin1_General_CI_AI
                    = ISNULL(CONVERT(nvarchar(max),p.observacao_pedido),N'') COLLATE Latin1_General_CI_AI))""",
            origin, item, exam).fetchone()
    if not proof:
        conflict("Paciente ou dados da reserva não correspondem ao pedido. Confira o vínculo antes de limpar.")
    reset_reserved(c,exam)
    if not mv:
        c.execute("""UPDATE dbo.t_pedidos_ame2 SET iap_id_exame=NULL,iap_conferido=0,
            iap_data_conf=NULL,iap_resp_conferencia=NULL WHERE id_origem_int=? AND id_item_pedido=? AND iap_id_exame=?""",
            origin, item, exam)
    if tabela_de_vinculo(c, "dbo.Web_Integracao_Etiquetas"):
        c.execute("UPDATE dbo.Web_Integracao_Etiquetas SET GerarEtiqueta=0 WHERE Id_Exame=?", exam)
    c.execute("""UPDATE dbo.IntegradorEtiqueta SET cancelada=SYSUTCDATETIME() WHERE origem=? AND item=?
        AND exame=? AND confirmada IS NULL AND cancelada IS NULL""", origin,item,exam)
    event(c, origin, item, exam, "DESASSOCIACAO", None, user, reason)


def cancel_orders(c, origin, expected, reason, user, mv=False):
    table=queue_table(mv)
    lock_source(c, origin)
    slots = ",".join("?" for _ in expected)
    rows = c.execute(f"""SELECT p.id_item_pedido,NULLIF(LTRIM(RTRIM(p.iap_id_exame)),'') AS exame,
            p.iap_status,p.iap_entregue,p.iap_data_entrega,
            CASE WHEN EXISTS (SELECT 1 FROM dbo.IntegradorEnvioSalutem l
                WHERE l.origem=p.id_origem_int AND l.item=p.id_item_pedido
                {"AND l.simulado=0" if mv is True else ""} AND l.estado IN ('ENVIADO','A_CONFIRMAR')) THEN 1 ELSE 0 END AS entrega
        FROM {table} p WITH (UPDLOCK,HOLDLOCK)
        WHERE p.id_origem_int=? AND p.id_item_pedido IN ({slots})
        ORDER BY p.id_item_pedido""", origin, *expected).fetchall()
    if len(rows) != len(expected):
        conflict("Um pedido não foi localizado na origem selecionada. Atualize a lista.")
    pending = []
    for item, exam, status, sent, delivered_at, delivery in rows:
        if (status or "").strip().upper() == "CANCELADO":
            continue
        if status is not None or sent or delivered_at or delivery:
            conflict(f"Pedido {item} com envio em andamento, a confirmar ou já entregue.")
        if expected[item] != exam:
            conflict(f"O vínculo do pedido {item} mudou. Atualize a lista.")
        pending.append((item, exam))
    if not pending:
        return 0
    for item, exam in pending:
        if exam:
            try:
                unlink(c, origin, item, exam, reason, user,mv)
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
                conflict(f"Pedido {item}, exame {exam}. {exc.detail}")
    if not mv:
        slots = ",".join("?" for _ in pending)
        c.execute(f"""UPDATE dbo.t_pedidos_ame2 SET iap_status=N'CANCELADO',iap_conferido=0,
        iap_data_conf=NULL,iap_resp_conferencia=NULL WHERE id_origem_int=? AND id_item_pedido IN ({slots})""",
        origin, *(item for item, _ in pending))
    c.executemany("""INSERT dbo.IntegradorPedidoCancelado(origem,item,exame,usuario,motivo)
        VALUES(?,?,?,?,?)""", [(origin,item,exam,user,reason) for item,exam in pending])
    return len(pending)
