-- Alocador compartilhado pelo ano e prefixo, homologado no IAP Web (010a).
SET NOCOUNT ON;
SET XACT_ABORT ON;
GO

IF OBJECT_ID(N'dbo.Web_Integracao_Sequencia_IdExame',N'U') IS NULL
BEGIN
 CREATE TABLE dbo.Web_Integracao_Sequencia_IdExame
 (
  Prefixo char(1) NOT NULL,
  Ano smallint NOT NULL,
  UltimoNumero int NOT NULL,
  AtualizadoEmUtc datetime2(3) NOT NULL CONSTRAINT DF_WebIntegrSeq_Data DEFAULT SYSUTCDATETIME(),
  CONSTRAINT PK_Web_Integracao_Sequencia_IdExame PRIMARY KEY (Prefixo,Ano),
  CONSTRAINT CK_WebIntegrSeq_Ano CHECK (Ano BETWEEN 2026 AND 2099),
  CONSTRAINT CK_WebIntegrSeq_Num CHECK (UltimoNumero BETWEEN 0 AND 999999)
 );
END;
GO

CREATE OR ALTER PROCEDURE dbo.Web_Integracao_AlocarFaixa
  @Prefixo char(1),
  @Ano smallint,
  @Quantidade int,
  @Inicio int OUTPUT,
  @Fim int OUTPUT
WITH EXECUTE AS OWNER
AS
BEGIN
 SET NOCOUNT ON;
 IF @@TRANCOUNT<1 THROW 51027,N'A alocação de IDs exige transação explícita do chamador.',1;
 IF @Prefixo COLLATE Latin1_General_100_BIN2 NOT LIKE '[A-Z]'
    THROW 51028,N'Prefixo de exame não homologado.',1;
 IF @Ano<2026 OR @Ano>2099 OR @Ano<>YEAR(GETDATE()) OR @Quantidade<1 OR @Quantidade>500
    THROW 51029,N'Ano ou quantidade inválidos para alocação de exames.',1;

 DECLARE @YY char(2)=RIGHT('0'+CONVERT(varchar(2),@Ano%100),2);
 DECLARE @PrefixoAno varchar(3)=@Prefixo+@YY;
 DECLARE @Resource nvarchar(255)=N'IAP_ID_EXAME_'+@PrefixoAno;
 DECLARE @Lock int,@Atual int=0,@Banco int=0,@MaxTexto nvarchar(6);

 -- Compatível com o recurso IAP_ID_EXAME_B26 do Delphi TASY recente.
 EXEC @Lock=sys.sp_getapplock @Resource=@Resource,@LockMode='Exclusive',
      @LockOwner='Transaction',@LockTimeout=15000;
 IF @Lock<0 THROW 51018,N'Numeração anual ocupada. Tente novamente.',1;

 IF NOT EXISTS (
    SELECT 1 FROM sys.columns c JOIN sys.types t ON t.user_type_id=c.user_type_id
    WHERE c.object_id=OBJECT_ID(N'dbo.T_Exames') AND c.name=N'ID_EXAME'
      AND ((t.name IN (N'nvarchar',N'nchar') AND c.max_length>=18)
           OR (t.name IN (N'varchar',N'char') AND c.max_length>=9))
 ) THROW 51019,N'T_Exames.ID_EXAME ainda não aceita nove caracteres.',1;

 -- Sem índice ÚNICO, o legado que não usa sp_getapplock pode colidir.
 IF NOT EXISTS (
      SELECT 1 FROM sys.indexes i
      JOIN sys.index_columns k ON k.object_id=i.object_id AND k.index_id=i.index_id AND k.key_ordinal=1
      JOIN sys.columns c ON c.object_id=k.object_id AND c.column_id=k.column_id
      WHERE i.object_id=OBJECT_ID(N'dbo.T_Exames') AND i.is_unique=1 AND i.has_filter=0
        AND LOWER(c.name)=N'id_exame'
        AND NOT EXISTS(SELECT 1 FROM sys.index_columns k2
                       WHERE k2.object_id=i.object_id AND k2.index_id=i.index_id AND k2.key_ordinal>1)
 ) THROW 51020,N'T_Exames precisa de chave/índice ÚNICO em ID_EXAME.',1;

 -- Recusa bancos com numeração anual mista que represente o mesmo ordinal duas vezes.
 IF @Ano>=2027 AND EXISTS (
     SELECT 1 FROM dbo.T_Exames WITH (UPDLOCK,HOLDLOCK)
     WHERE Id_Exame LIKE @PrefixoAno+'%' AND LEN(Id_Exame)=8
     UNION ALL
     SELECT 1 FROM dbo.T_Arq_Exames WITH (UPDLOCK,HOLDLOCK)
     WHERE Id_Exame LIKE @PrefixoAno+'%' AND LEN(Id_Exame)=8
 ) THROW 51025,N'IDs de 2027 com cinco dígitos encontrados; corrija o legado primeiro.',1;
 IF @Ano=2026 AND EXISTS (
     SELECT 1 FROM dbo.T_Exames WITH (UPDLOCK,HOLDLOCK)
     WHERE Id_Exame LIKE @PrefixoAno+'%' AND LEN(Id_Exame)=9
       AND SUBSTRING(Id_Exame,4,6)<N'100000'
       AND SUBSTRING(Id_Exame,4,6) COLLATE Latin1_General_100_BIN2 NOT LIKE N'%[^0-9]%'
     UNION ALL
     SELECT 1 FROM dbo.T_Arq_Exames WITH (UPDLOCK,HOLDLOCK)
     WHERE Id_Exame LIKE @PrefixoAno+'%' AND LEN(Id_Exame)=9
       AND SUBSTRING(Id_Exame,4,6)<N'100000'
       AND SUBSTRING(Id_Exame,4,6) COLLATE Latin1_General_100_BIN2 NOT LIKE N'%[^0-9]%'
 ) THROW 51026,N'IDs de 2026 com seis dígitos abaixo de 100000 encontrados.',1;

 -- Exemplo: MAX textual entre B2699999 e B26100000 é errado!
 -- Padronizar D6 antes de tomar o MAX sobre a base atual + arquivo.
 SELECT @MaxTexto=MAX(RIGHT(N'000000'+SUBSTRING(x.Id_Exame,4,6),6))
 FROM (
   SELECT ID_EXAME FROM dbo.T_Exames WITH (UPDLOCK,HOLDLOCK) WHERE ID_EXAME LIKE @PrefixoAno+'%'
   UNION ALL
   SELECT ID_EXAME FROM dbo.T_Arq_Exames WITH (UPDLOCK,HOLDLOCK) WHERE ID_EXAME LIKE @PrefixoAno+'%'
 ) x
 WHERE LEN(x.Id_Exame) IN (8,9)
   AND SUBSTRING(x.Id_Exame,4,6) COLLATE Latin1_General_100_BIN2 NOT LIKE N'%[^0-9]%';

 SET @Banco=ISNULL(CONVERT(int,@MaxTexto),0);
 SELECT @Atual=UltimoNumero FROM dbo.Web_Integracao_Sequencia_IdExame WITH (UPDLOCK,HOLDLOCK)
 WHERE Prefixo=@Prefixo AND Ano=@Ano;
 IF ISNULL(@Atual,0)<@Banco SET @Atual=@Banco;
 SET @Inicio=ISNULL(@Atual,0)+1;
 SET @Fim=@Inicio+@Quantidade-1;
 IF @Fim>999999 THROW 51021,N'Limite anual de seis dígitos atingido.',1;

 IF EXISTS(SELECT 1 FROM dbo.Web_Integracao_Sequencia_IdExame
           WHERE Prefixo=@Prefixo AND Ano=@Ano)
   UPDATE dbo.Web_Integracao_Sequencia_IdExame
   SET UltimoNumero=@Fim,AtualizadoEmUtc=SYSUTCDATETIME()
   WHERE Prefixo=@Prefixo AND Ano=@Ano;
 ELSE
   INSERT dbo.Web_Integracao_Sequencia_IdExame(Prefixo,Ano,UltimoNumero)
   VALUES(@Prefixo,@Ano,@Fim);
END;
GO
