IF COL_LENGTH('dbo.t_pedidos_ame2','convenio') IS NULL
    ALTER TABLE dbo.t_pedidos_ame2 ADD convenio nvarchar(4000) NULL;
IF COL_LENGTH('dbo.t_pedidos_ame2','crm_medico') IS NULL
    ALTER TABLE dbo.t_pedidos_ame2 ADD crm_medico nvarchar(40) NULL;
