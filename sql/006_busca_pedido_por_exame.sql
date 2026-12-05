IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

-- A fila verifica se cada exame aparece em apenas um pedido, inclusive entre origens.
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes i
    JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal=1
    WHERE i.object_id=OBJECT_ID(N'dbo.t_pedidos_ame2') AND i.type IN (1,2)
      AND i.is_disabled=0 AND i.is_hypothetical=0 AND i.has_filter=0
      AND COL_NAME(k.object_id,k.column_id)=N'iap_id_exame'
)
    CREATE INDEX IX_Integrador_Pedido_Exame ON dbo.t_pedidos_ame2 (iap_id_exame);
