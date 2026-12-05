IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH(N'dbo.t_pedidos_ame2', N'integrador_recebido_em') IS NULL
BEGIN
    -- Sem WITH VALUES: a data do deploy nunca vira a data de recebimento do acervo.
    ALTER TABLE dbo.t_pedidos_ame2 ADD
        integrador_recebido_em datetime2(3) NULL CONSTRAINT DF_Integrador_Recebido
            DEFAULT (CONVERT(datetime2(3), (SYSUTCDATETIME() AT TIME ZONE 'UTC') AT TIME ZONE 'E. South America Standard Time')),
        integrador_fuso_incerto bit NULL;
    EXEC(N'UPDATE p SET integrador_recebido_em=p.iap_data_sincronismo,integrador_fuso_incerto=1
        FROM dbo.t_pedidos_ame2 p WHERE p.iap_data_sincronismo IS NOT NULL;
        UPDATE p SET integrador_recebido_em=CONVERT(datetime2(3),
            (p.iap_data_sincronismo AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time''),integrador_fuso_incerto=NULL
        FROM dbo.t_pedidos_ame2 p
        WHERE EXISTS (SELECT 1 FROM dbo.IntegradorImportacaoItem i JOIN dbo.IntegradorImportacaoExecucao r
            ON r.id=i.execucao WHERE i.item=p.id_item_pedido AND r.origem=p.id_origem_int AND i.erro IS NULL
            AND p.iap_data_sincronismo>=DATEADD(millisecond,-4,r.inicio)
            AND (r.fim IS NULL OR p.iap_data_sincronismo<=DATEADD(millisecond,4,r.fim)))
            AND p.iap_data_sincronismo IS NOT NULL;');
END;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID(N'dbo.t_pedidos_ame2')
               AND name=N'IX_Integrador_Origem_Recebimento')
    EXEC(N'CREATE INDEX IX_Integrador_Origem_Recebimento ON dbo.t_pedidos_ame2
        (id_origem_int,integrador_recebido_em DESC,dt_pedido DESC,id_item_pedido DESC)
        INCLUDE (iap_id_exame,iap_entregue,iap_data_entrega,iap_status)');
IF OBJECT_ID(N'dbo.IntegradorPedidoCancelado',N'U') IS NULL
    CREATE TABLE dbo.IntegradorPedidoCancelado (
        origem int NOT NULL, item bigint NOT NULL, exame nvarchar(9) NULL, usuario nvarchar(20) NOT NULL,
        motivo nvarchar(300) NOT NULL, em_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
        PRIMARY KEY(origem,item)
    );
COMMIT;
