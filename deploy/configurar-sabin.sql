-- Execute no banco EXAMES2026 da instância de homologação.
IF DB_NAME() <> N'EXAMES2026'
    THROW 51202, N'Selecione o banco EXAMES2026 de homologação.', 1;

SET NOCOUNT ON;
SET XACT_ABORT ON;
BEGIN TRANSACTION;

DECLARE @id int, @total int, @ativos int;
SELECT @total=COUNT(*), @id=MIN(id_origem_int),
       @ativos=SUM(CASE WHEN ativo=1 AND ISNULL(LTRIM(RTRIM(NOME_SISTEMA)),N'') COLLATE Latin1_General_CI_AI
                        IN (N'MV',N'CONNECTBIT',N'MV CONNECTBIT',N'') THEN 1 ELSE 0 END)
FROM dbo.t_config_integracoes WITH (UPDLOCK,HOLDLOCK)
WHERE id_origem_int>0 AND NOME_INTEGRACAO COLLATE Latin1_General_CI_AI LIKE N'%ALBERT SABIN%';

IF @total=0
BEGIN
    INSERT dbo.t_config_integracoes (NOME_INTEGRACAO,NOME_SISTEMA,ativo)
    VALUES (N'Hospital Albert Sabin',N'MV',1);
    SET @id=CONVERT(int,SCOPE_IDENTITY());
END
ELSE IF @ativos=1
    SELECT @id=id_origem_int FROM dbo.t_config_integracoes
    WHERE id_origem_int>0 AND NOME_INTEGRACAO COLLATE Latin1_General_CI_AI LIKE N'%ALBERT SABIN%'
      AND ativo=1 AND ISNULL(LTRIM(RTRIM(NOME_SISTEMA)),N'') COLLATE Latin1_General_CI_AI
          IN (N'MV',N'CONNECTBIT',N'MV CONNECTBIT',N'');
ELSE IF @total=1
    UPDATE dbo.t_config_integracoes SET NOME_SISTEMA=N'MV', ativo=1 WHERE id_origem_int=@id;
ELSE
BEGIN
    SELECT id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo FROM dbo.t_config_integracoes
    WHERE id_origem_int>0 AND NOME_INTEGRACAO COLLATE Latin1_General_CI_AI LIKE N'%ALBERT SABIN%';
    ROLLBACK TRANSACTION;
    THROW 51203, N'Há vários cadastros do Albert Sabin. Selecione qual deve ficar ativo com o sistema MV.', 1;
END;

COMMIT TRANSACTION;
SELECT id_origem_int,NOME_INTEGRACAO,NOME_SISTEMA,ativo FROM dbo.t_config_integracoes WHERE id_origem_int=@id;
