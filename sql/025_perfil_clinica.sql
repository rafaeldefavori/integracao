IF DB_NAME()<>N'EXAMES2026' THROW 51200,'Catalogo inesperado.',1;
IF OBJECT_ID('dbo.IntegradorPerfilClinica','U') IS NULL
 CREATE TABLE dbo.IntegradorPerfilClinica(
 titular int PRIMARY KEY,email nvarchar(180) NULL,crm nvarchar(40) NULL,telefone nvarchar(35) NULL);
