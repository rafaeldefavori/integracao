IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;

SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'dbo.IntegradorAgendaEnvio',N'U') IS NULL
BEGIN
    CREATE TABLE dbo.IntegradorAgendaEnvio (
        id int IDENTITY PRIMARY KEY, horario char(5) NOT NULL UNIQUE,
        ativo bit NOT NULL, cenario varchar(8) NOT NULL CHECK(cenario IN ('positivo','negativo')),
        proxima datetime2(0) NULL, responsavel nvarchar(20) NOT NULL,
        versao int NOT NULL DEFAULT 1
    );
    CREATE TABLE dbo.IntegradorAgendaOrigem (
        agenda int NOT NULL REFERENCES dbo.IntegradorAgendaEnvio(id), origem int NOT NULL,
        PRIMARY KEY(agenda,origem)
    );
    CREATE TABLE dbo.IntegradorAgendaAlteracao (
        id bigint IDENTITY PRIMARY KEY, agenda int NOT NULL REFERENCES dbo.IntegradorAgendaEnvio(id),
        horario char(5) NOT NULL, ativo bit NOT NULL, cenario varchar(8) NOT NULL,
        origens varchar(max) NOT NULL, usuario nvarchar(20) NOT NULL,
        gravada datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME()
    );
    CREATE TABLE dbo.IntegradorAgendaExecucao (
        id bigint IDENTITY PRIMARY KEY, agenda int NOT NULL REFERENCES dbo.IntegradorAgendaEnvio(id),
        prevista datetime2(0) NOT NULL, origem int NOT NULL, responsavel nvarchar(20) NOT NULL,
        cenario varchar(8) NOT NULL, preparada bit NOT NULL DEFAULT 0,
        encerrada datetime2(3) NULL, erro nvarchar(240) NULL,
        UNIQUE(agenda,prevista,origem)
    );
    CREATE INDEX IX_IntegradorAgendaExecucao_Aberta ON dbo.IntegradorAgendaExecucao(encerrada,id);
    CREATE TABLE dbo.IntegradorAgendaItem (
        execucao bigint NOT NULL REFERENCES dbo.IntegradorAgendaExecucao(id),
        item bigint NOT NULL, exame nvarchar(9) NOT NULL,
        estado varchar(12) NULL CHECK(estado IN ('ENVIADO','FALHA','IGNORADO')),
        detalhe nvarchar(240) NULL, PRIMARY KEY(execucao,item)
    );
    CREATE INDEX IX_IntegradorAgendaItem_Pendente ON dbo.IntegradorAgendaItem(execucao,estado,item);
    ALTER TABLE dbo.IntegradorEnvioSalutem ADD execucao bigint NULL REFERENCES dbo.IntegradorAgendaExecucao(id);
END;
COMMIT;
