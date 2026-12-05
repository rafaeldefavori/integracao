IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.t_pedidos_ame2')
               AND name=N'IX_Integrador_Origem_Data_Item')
    CREATE INDEX IX_Integrador_Origem_Data_Item ON dbo.t_pedidos_ame2
        (id_origem_int,dt_pedido DESC,id_item_pedido DESC)
        INCLUDE (iap_id_exame,iap_entregue,iap_data_entrega);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.T_Pacientes')
               AND name=N'IX_Integrador_Nascimento_Nome')
    CREATE INDEX IX_Integrador_Nascimento_Nome ON dbo.T_Pacientes
        (Data_Nascimento) INCLUDE (Nome_Paciente,No_Paciente);
