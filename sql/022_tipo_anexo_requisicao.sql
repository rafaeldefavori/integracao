IF DB_NAME() <> N'EXAMES2026' THROW 51200,'Selecione EXAMES2026 na homologação.',1;
IF COL_LENGTH('dbo.IntegradorReqDoc','categoria') IS NULL
 ALTER TABLE dbo.IntegradorReqDoc ADD categoria nvarchar(50) NOT NULL CONSTRAINT DF_ReqDocCategoria DEFAULT N'Outros Exames' WITH VALUES;
