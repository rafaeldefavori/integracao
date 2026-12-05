/*
  Execute no SSMS, em uma nova janela conectada ao EXAMES2026 de homologação.
  Acrescenta as colunas ausentes às duas tabelas na mesma transação.
  As novas colunas aceitam NULL e não recebem valor padrão.
*/
SET NOCOUNT ON;

IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione o EXAMES2026 de homologação antes de executar.', 16, 1);
    RETURN;
END;

DECLARE @campos TABLE (ordem int PRIMARY KEY, nome sysname, tipo sysname);
INSERT INTO @campos (ordem, nome, tipo) VALUES
    (1, N'unidade_reserva', N'int'),
    (2, N'unidade_entrada', N'int'),
    (3, N'unidade_execucao', N'int'),
    (4, N'laudo_assinado_citotecnico_1', N'bit'),
    (5, N'laudo_assinado_citotecnico_2', N'bit');

DECLARE @tabelas TABLE (ordem int PRIMARY KEY, nome sysname, id int);
INSERT INTO @tabelas (ordem, nome, id) VALUES
    (1, N'T_Exames', OBJECT_ID(N'dbo.T_Exames', N'U')),
    (2, N'T_Arq_Exames', OBJECT_ID(N'dbo.T_Arq_Exames', N'U'));

IF EXISTS (SELECT 1 FROM @tabelas WHERE id IS NULL)
BEGIN
    RAISERROR(N'Confira se dbo.T_Exames e dbo.T_Arq_Exames estão visíveis neste banco.', 16, 1);
    RETURN;
END;

DECLARE @ordem int = 1, @id int, @tabela sysname, @lista nvarchar(max),
        @sql nvarchar(max), @erro nvarchar(2048), @lock int;

BEGIN TRY
    BEGIN TRANSACTION;
    EXEC @lock = sys.sp_getapplock
        @Resource = N'IAP:alinhar_colunas_exames_homologacao',
        @LockMode = N'Exclusive', @LockOwner = N'Transaction', @LockTimeout = 15000;
    IF @lock < 0
        RAISERROR(N'Outra execução está em andamento. Tente novamente.', 16, 1);

    SELECT TOP (1) @erro = N'Confira a definição existente de dbo.'
        + QUOTENAME(t.nome) + N'.' + QUOTENAME(f.nome)
        + N'. Esperado: ' + f.tipo + N' NULL, coluna comum.'
    FROM @tabelas AS t
    JOIN sys.columns AS c ON c.object_id = t.id
    JOIN @campos AS f ON f.nome = c.name
    WHERE c.user_type_id <> TYPE_ID(f.tipo) OR c.is_nullable = 0 OR c.is_computed = 1
    ORDER BY t.ordem, f.ordem;
    IF @erro IS NOT NULL
        RAISERROR(N'%s', 16, 1, @erro);

    WHILE @ordem <= 2
    BEGIN
        SELECT @tabela = nome, @id = id FROM @tabelas WHERE ordem = @ordem;
        SELECT @lista = STUFF((
            SELECT N', ' + QUOTENAME(f.nome) + N' ' + f.tipo + N' NULL'
            FROM @campos AS f
            WHERE NOT EXISTS (
                SELECT 1 FROM sys.columns AS c WHERE c.object_id = @id AND c.name = f.nome
            )
            ORDER BY f.ordem
            FOR XML PATH(''), TYPE
        ).value('.', 'nvarchar(max)'), 1, 2, N'');

        IF LEN(@lista) > 0
        BEGIN
            SET @sql = N'ALTER TABLE dbo.' + QUOTENAME(@tabela) + N' ADD ' + @lista;
            EXEC sys.sp_executesql @sql;
        END;
        SET @ordem = @ordem + 1;
    END;
    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    SET @erro = ERROR_MESSAGE();
    RAISERROR(N'%s', 16, 1, @erro);
    RETURN;
END CATCH;

SELECT t.nome AS tabela, c.name AS coluna, TYPE_NAME(c.user_type_id) AS tipo,
       c.is_nullable AS aceita_nulo
FROM @tabelas AS t
JOIN sys.columns AS c ON c.object_id = t.id
JOIN @campos AS f ON f.nome = c.name
ORDER BY t.ordem, f.ordem;
