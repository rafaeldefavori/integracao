IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na homologação.',16,1);
    RETURN;
END;
IF COL_LENGTH('dbo.IntegradorPedido','tasy_paciente') IS NULL
    ALTER TABLE dbo.IntegradorPedido ADD tasy_paciente int NULL;
IF OBJECT_ID('dbo.IntegradorTasyItemHistorico','U') IS NULL
    CREATE TABLE dbo.IntegradorTasyItemHistorico(origem int NOT NULL,item bigint NOT NULL,
        sequencia_id bigint NOT NULL,pedido bigint NOT NULL,PRIMARY KEY(origem,item));

IF COL_LENGTH('dbo.IntegradorAgendaEnvio','tasy_modo') IS NULL
    ALTER TABLE dbo.IntegradorAgendaEnvio ADD tasy_modo varchar(12) NOT NULL DEFAULT 'unitario';
IF COL_LENGTH('dbo.IntegradorAgendaExecucao','tasy_modo') IS NULL
    ALTER TABLE dbo.IntegradorAgendaExecucao ADD tasy_modo varchar(12) NOT NULL DEFAULT 'unitario';
IF COL_LENGTH('dbo.IntegradorAgendaAlteracao','tasy_modo') IS NULL
    ALTER TABLE dbo.IntegradorAgendaAlteracao ADD tasy_modo varchar(12) NULL;
-- O identificador par representa a sequência sem vínculo, ou seu número legado direto.
-- O identificador ímpar representa um vínculo individual, inclusive os criados pelo Delphi.
IF OBJECT_ID('dbo.T_Tasy_Prescricoes','U') IS NULL OR COL_LENGTH('dbo.T_Tasy_Exames_Vinculo','ID') IS NULL RETURN;
EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorFilaTasy AS
WITH vinculos AS (
    SELECT COALESCE(NULLIF(v.ID_TASY_PRESCRICAO,0),old.ID) AS sequencia_id,
        v.ID*2+1 AS item,v.ID_EXAME AS exame,v.STATUS_ENVIO AS status,
        v.DT_ETIQUETA_SOLICITADA AS solicitada,v.DT_ETIQUETA_IMPRESSA AS impresso,v.USUARIO_CONFIRMACAO_ETIQUETA AS operador
    FROM dbo.T_Tasy_Exames_Vinculo v LEFT JOIN dbo.T_Tasy_Prescricoes old ON ISNULL(v.ID_TASY_PRESCRICAO,0)=0
        AND old.NR_PRESCRICAO=v.NR_PRESCRICAO AND old.NR_SEQUENCIA=v.NR_SEQUENCIA
), slots AS (
    SELECT sequencia_id,item,exame,status,solicitada,impresso,operador FROM vinculos
    UNION ALL
    SELECT p.ID,p.ID*2,NULLIF(RTRIM(p.ID_EXAME),''''),NULL,NULL,NULL,NULL
    FROM dbo.T_Tasy_Prescricoes p WHERE NOT EXISTS (SELECT 1 FROM vinculos v
        WHERE v.sequencia_id=p.ID AND (NULLIF(RTRIM(p.ID_EXAME),'''') IS NULL OR v.exame=p.ID_EXAME))
)
SELECT c.id_origem_int,slot.item AS id_item_pedido,p.ID AS sequencia_id,p.NR_PRESCRICAO AS pedido,
    p.NR_SEQUENCIA AS codigo,p.ID AS codigo_pai,p.NR_ATENDIMENTO AS atendimento,
    p.NM_PACIENTE AS nm_paciente,p.DT_NASCIMENTO AS dt_nascimento,p.NR_CPF AS cpf,
    CAST(NULL AS nvarchar(20)) AS celular,p.IE_SEXO AS sexo,p.NM_MEDICO AS nm_medico,
    COALESCE(NULLIF(p.DS_PROCEDIMENTO,N''''),p.NM_EXAME) AS exame,
    CONCAT(p.DS_MATERIAL_EXAME,CHAR(10),p.DS_DADO_CLINICO,CHAR(10),p.DS_OBSERVACAO) AS observacao_pedido,
    p.DT_PRESCRICAO AS dt_pedido,p.DT_RECEBIMENTO AS integrador_recebido_em,0 AS integrador_fuso_incerto,
    COALESCE(h.tasy_paciente,ident.paciente) AS vinculo,
    CASE WHEN h.paciente_conferido>0 AND NOT EXISTS(
        SELECT 1 FROM dbo.T_Tasy_Prescricoes sibling WHERE sibling.NR_PRESCRICAO=p.NR_PRESCRICAO
            AND (ISNULL(LTRIM(RTRIM(sibling.NM_PACIENTE)),N'''') COLLATE Latin1_General_CI_AI
                     <>ISNULL(LTRIM(RTRIM(p.NM_PACIENTE)),N'''') COLLATE Latin1_General_CI_AI
              OR ISNULL(CONVERT(char(8),sibling.DT_NASCIMENTO,112),'''')<>ISNULL(CONVERT(char(8),p.DT_NASCIMENTO,112),'''')))
        THEN 1 ELSE 0 END AS iap_conferido,slot.exame AS iap_id_exame,
    CASE WHEN LEN(p.NR_PRONTUARIO) BETWEEN 1 AND 18 AND p.NR_PRONTUARIO NOT LIKE ''%[^0-9]%''
        THEN CONVERT(bigint,p.NR_PRONTUARIO) END AS prontuario,
    CASE WHEN p.CANCELADO=1 THEN ''CANCELADO'' WHEN l.id IS NOT NULL THEN ''OK''
        WHEN slot.status IS NOT NULL AND slot.status NOT IN (''PENDENTE'',''FALHA'',''ERRO'') THEN slot.status END AS iap_status,
    CASE WHEN l.id IS NOT NULL OR slot.status IN (''ENVIADO'',''OK'',''SUCESSO'') THEN 1 ELSE 0 END AS iap_entregue,
    l.criado AS iap_data_entrega,slot.status AS status_legado,slot.solicitada AS solicitada_legado,slot.impresso AS impresso_legado,
    slot.operador AS operador_impressao,p.MOTIVO_CANCELAMENTO AS motivo_legado
FROM dbo.T_Tasy_Prescricoes p
CROSS JOIN dbo.t_config_integracoes c
JOIN slots slot ON slot.sequencia_id=p.ID
LEFT JOIN dbo.IntegradorPedido h ON h.origem=c.id_origem_int AND h.pedido=p.NR_PRESCRICAO
LEFT JOIN dbo.IntegradorPacienteImportacao ident ON ident.origem=c.id_origem_int AND ident.pedido=p.NR_PRESCRICAO
OUTER APPLY (SELECT TOP(1) id,criado FROM dbo.IntegradorEnvioSalutem
    WHERE origem=c.id_origem_int AND item=slot.item AND exame=slot.exame AND estado=''ENVIADO'' ORDER BY id DESC) l
WHERE c.NOME_INTEGRACAO COLLATE Latin1_General_CI_AI LIKE N''%SEPACO%''
    AND (c.NOME_SISTEMA COLLATE Latin1_General_CI_AI LIKE N''%TASY%'' OR ISNULL(LTRIM(RTRIM(c.NOME_SISTEMA)),N'''')=N'''')');
