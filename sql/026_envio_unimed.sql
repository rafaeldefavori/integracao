IF COL_LENGTH('dbo.IntegradorAgendaEnvio','unimed_real') IS NULL
    ALTER TABLE dbo.IntegradorAgendaEnvio ADD unimed_real bit NOT NULL DEFAULT 0;
IF COL_LENGTH('dbo.IntegradorAgendaExecucao','unimed_real') IS NULL
    ALTER TABLE dbo.IntegradorAgendaExecucao ADD unimed_real bit NOT NULL DEFAULT 0;
IF COL_LENGTH('dbo.IntegradorAgendaAlteracao','unimed_real') IS NULL
    ALTER TABLE dbo.IntegradorAgendaAlteracao ADD unimed_real bit NOT NULL DEFAULT 0;
