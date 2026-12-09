IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH('dbo.IntegradorPedidoItem','paciente_conferido') IS NULL
BEGIN
    ALTER TABLE dbo.IntegradorPedidoItem ADD paciente_conferido int NULL;
    EXEC(N'UPDATE i SET paciente_conferido=p.paciente_conferido FROM dbo.IntegradorPedidoItem i
           JOIN dbo.IntegradorPedido p ON p.origem=i.origem AND p.pedido=i.pedido');
END;
IF NOT EXISTS(SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.IntegradorPedidoItem') AND name='UX_IntegradorPedidoItem_id')
    CREATE UNIQUE INDEX UX_IntegradorPedidoItem_id ON dbo.IntegradorPedidoItem(origem,item_legado);
IF COL_LENGTH('dbo.IntegradorEnvioSalutem','codigo_pai') IS NULL
    ALTER TABLE dbo.IntegradorEnvioSalutem ADD codigo_pai bigint NULL,codigo bigint NULL;
IF COL_LENGTH('dbo.IntegradorPedidoConferencia','item') IS NULL
    ALTER TABLE dbo.IntegradorPedidoConferencia ADD item bigint NULL, acao nvarchar(40) NULL;
COMMIT;
DECLARE @view nvarchar(max)=N'CREATE OR ALTER VIEW dbo.IntegradorFilaUnimed AS
SELECT i.origem AS id_origem_int,i.item_legado AS id_item_pedido,i.pedido,i.codigo_pai,i.codigo,p.atendimento,
    p.nome AS nm_paciente,CONVERT(date,JSON_VALUE(r.Payload,''$.dtNascimento''),23) AS dt_nascimento,
    JSON_VALUE(r.Payload,''$.nrCpf'') AS cpf,JSON_VALUE(r.Payload,''$.telefone'') AS celular,
    JSON_VALUE(r.Payload,''$.sexo'') AS sexo,JSON_VALUE(r.Payload,''$.medicoSolicitante'') AS nm_medico,
    JSON_VALUE(r.Payload,''$.crmSolicitante'') AS crm_solicitante,
    CONCAT(i.descricao,N'' · '',JSON_VALUE(r.Payload,''$.procedimento'')) AS exame,
    CONCAT(JSON_VALUE(r.Payload,''$.naturezaMaterial''),CHAR(10),JSON_VALUE(r.Payload,''$.diagnostico''),CHAR(10),
        JSON_VALUE(r.Payload,''$.diagnosticoCli''),CHAR(10),JSON_VALUE(r.Payload,''$.relatorioCli'')) AS observacao_pedido,
    CONVERT(datetime2(3),(p.recebido_utc AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') AS dt_pedido,
    CONVERT(datetime2(3),(p.importado_utc AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') AS integrador_recebido_em,
    0 AS integrador_fuso_incerto,r.NoPaciente AS vinculo,CASE WHEN p.paciente_conferido=r.NoPaciente AND r.NoPaciente>0 THEN 1 ELSE 0 END AS iap_conferido,
    CASE WHEN v.total=1 THEN v.exame END AS iap_id_exame,
    CONVERT(bigint,JSON_VALUE(r.Payload,''$.prontuario'')) AS prontuario,
    CASE WHEN cancelado.item IS NOT NULL THEN ''CANCELADO'' WHEN v.total>1 THEN ''VÍNCULO MÚLTIPLO''
         WHEN enviado.id IS NOT NULL THEN ''OK'' ELSE legado.estado END AS iap_status,
    CASE WHEN enviado.id IS NOT NULL OR legado.estado=''ENVIADO'' THEN 1 ELSE 0 END AS iap_entregue,enviado.criado AS iap_data_entrega
FROM dbo.IntegradorPedidoItem i
JOIN dbo.IntegradorPedido p ON p.origem=i.origem AND p.pedido=i.pedido
JOIN dbo.T_Unimed_Itens leg ON leg.IdItem=i.item_legado AND leg.IdRecebimento=i.pedido
    AND leg.CodigoPai=i.codigo_pai AND leg.Codigo=i.codigo
JOIN dbo.T_Unimed_Recebimentos r ON r.IdRecebimento=i.pedido
OUTER APPLY(SELECT COUNT_BIG(*) AS total,MAX(IdExame) AS exame FROM dbo.T_Unimed_Exames_Vinculo WHERE IdItem=i.item_legado) v
LEFT JOIN dbo.IntegradorPedidoCancelado cancelado ON cancelado.origem=i.origem AND cancelado.item=i.item_legado
OUTER APPLY(SELECT TOP(1) l.id,l.criado FROM dbo.IntegradorEnvioSalutem l WHERE l.origem=i.origem AND l.item=i.item_legado
    AND l.exame=v.exame AND l.simulado=0 AND l.estado=''ENVIADO'' ORDER BY l.id DESC) enviado
';
IF OBJECT_ID(N'dbo.T_Unimed_Laudos_Envios',N'U') IS NOT NULL
    SET @view+=N'OUTER APPLY(SELECT TOP(1) CASE WHEN Estado IN (''ENVIADO'',''SUCESSO'',''ACEITO'',''OK'') THEN ''ENVIADO'' ELSE ''VERIFICAR ENVIO LEGADO'' END AS estado
        FROM dbo.T_Unimed_Laudos_Envios WHERE IdItem=i.item_legado AND Estado NOT IN (''FALHA'',''ERRO'',''RECUSADO'')
        ORDER BY CASE WHEN Estado IN (''ENVIADO'',''SUCESSO'',''ACEITO'',''OK'') THEN 0 ELSE 1 END,IdEnvio DESC) legado';
ELSE SET @view+=N'OUTER APPLY(SELECT CAST(NULL AS varchar(30)) AS estado) legado';
EXEC(@view);
