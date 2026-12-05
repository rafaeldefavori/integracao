-- Contrato compartilhado com o integrador Delphi. Em instalações existentes,
-- os objetos legados continuam administrados pelo projeto de integração.
IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF COL_LENGTH(N'dbo.t_config_integracoes',N'NO_MEDICO_PADRAO') IS NULL
    ALTER TABLE dbo.t_config_integracoes ADD NO_MEDICO_PADRAO int NULL;

IF OBJECT_ID(N'dbo.T_Unimed_Recebimentos', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.T_Unimed_Recebimentos (
        IdRecebimento bigint NOT NULL CONSTRAINT PK_Unimed_Recebimentos PRIMARY KEY,
        UrlApi nvarchar(512) COLLATE Latin1_General_BIN2 NOT NULL,
        RecebidoEmUtc datetime2(3) NOT NULL,
        ImportadoEmUtc datetime2(3) NOT NULL CONSTRAINT DF_Unimed_Importado DEFAULT SYSUTCDATETIME(),
        ConfirmadoEmUtc datetime2(3) NULL,
        UsuarioImportacao nvarchar(128) NOT NULL,
        Payload nvarchar(max) NOT NULL,
        NoPaciente int NULL,
        UsuarioPaciente nvarchar(128) NULL,
        CONSTRAINT CK_Unimed_Payload CHECK (ISJSON(Payload) = 1)
    );
    CREATE INDEX IX_Unimed_ConfirmacaoPendente
        ON dbo.T_Unimed_Recebimentos (UrlApi, ConfirmadoEmUtc, IdRecebimento) INCLUDE (ImportadoEmUtc);
END;

IF OBJECT_ID(N'dbo.T_Unimed_Itens', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.T_Unimed_Itens (
        IdItem bigint IDENTITY NOT NULL CONSTRAINT PK_Unimed_Itens PRIMARY KEY,
        IdRecebimento bigint NOT NULL CONSTRAINT FK_Unimed_Itens_Recebimentos
            REFERENCES dbo.T_Unimed_Recebimentos (IdRecebimento),
        CodigoPai bigint NOT NULL,
        Codigo bigint NOT NULL,
        Descricao nvarchar(100) NOT NULL
    );
    CREATE INDEX IX_Unimed_Itens_Recebimento
        ON dbo.T_Unimed_Itens (IdRecebimento, CodigoPai, Codigo, IdItem) INCLUDE (Descricao);
END;

IF OBJECT_ID(N'dbo.T_Unimed_Exames_Vinculo', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.T_Unimed_Exames_Vinculo (
        IdExame nvarchar(9) COLLATE DATABASE_DEFAULT NOT NULL CONSTRAINT PK_Unimed_Exames_Vinculo PRIMARY KEY,
        IdItem bigint NOT NULL CONSTRAINT FK_Unimed_Vinculo_Itens REFERENCES dbo.T_Unimed_Itens (IdItem),
        Usuario nvarchar(128) NOT NULL,
        VinculadoEmUtc datetime2(3) NOT NULL CONSTRAINT DF_Unimed_Vinculo DEFAULT SYSUTCDATETIME()
    );
    CREATE INDEX IX_Unimed_Vinculo_Item ON dbo.T_Unimed_Exames_Vinculo (IdItem);
END;


IF OBJECT_ID(N'dbo.fn_Web_IAP_FormataIdExame') IS NULL
    EXEC(N'CREATE FUNCTION dbo.fn_Web_IAP_FormataIdExame(
    @Prefixo char(1),@Ano smallint,@Numero int
)
RETURNS nvarchar(9)
AS
BEGIN
    IF @Prefixo IS NULL OR @Ano NOT BETWEEN 2026 AND 2099
       OR @Numero NOT BETWEEN 1 AND 999999 RETURN NULL;
    DECLARE @YY char(2)=RIGHT(CONVERT(char(4),@Ano),2);
    DECLARE @Digitos int=CASE WHEN @Ano>=2027 OR @Numero>=100000 THEN 6 ELSE 5 END;
    RETURN @Prefixo+@YY+RIGHT(REPLICATE(''0'',@Digitos)+CONVERT(varchar(6),@Numero),@Digitos);
END;');
IF OBJECT_ID(N'dbo.Unimed_VincularPaciente', N'P') IS NULL
    EXEC(N'CREATE PROCEDURE dbo.Unimed_VincularPaciente
    @Id bigint, @Anterior int, @Paciente int, @Usuario nvarchar(128)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;

    DECLARE @Atual int;
    SELECT @Atual = ISNULL(NoPaciente, 0)
    FROM dbo.T_Unimed_Recebimentos WITH (UPDLOCK, HOLDLOCK)
    WHERE IdRecebimento = @Id;
    IF @Atual IS NULL OR @Atual <> @Anterior
        THROW 51000, ''O paciente foi alterado em outra sessao. Atualize a consulta.'', 1;
    IF @Paciente <= 0 OR NOT EXISTS (SELECT 1 FROM dbo.T_Pacientes WHERE No_Paciente = @Paciente)
        THROW 51000, ''Paciente IAP nao localizado.'', 1;
    IF @Atual <> @Paciente
    BEGIN
        IF EXISTS (SELECT 1 FROM dbo.T_Unimed_Itens I
                   JOIN dbo.T_Unimed_Exames_Vinculo V ON V.IdItem = I.IdItem
                   WHERE I.IdRecebimento = @Id)
            THROW 51000, ''O paciente nao pode ser trocado depois de vincular exames.'', 1;
        UPDATE dbo.T_Unimed_Recebimentos SET NoPaciente = @Paciente, UsuarioPaciente = @Usuario
        WHERE IdRecebimento = @Id;
    END;

    COMMIT;
END;');
IF OBJECT_ID(N'dbo.Unimed_Reservar', N'P') IS NULL
    EXEC(N'CREATE PROCEDURE dbo.Unimed_Reservar
    @Id bigint, @Item bigint, @Paciente int, @Quantidade int,
    @Origem int, @Procedencia nvarchar(255), @Medico int, @Usuario nvarchar(128)
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRY
        BEGIN TRANSACTION;

        IF @Quantidade IS NULL OR @Quantidade NOT BETWEEN 1 AND 99999
            THROW 51000, ''Quantidade total de exames invalida.'', 1;
        IF @Origem <= 0 OR NOT EXISTS (SELECT 1 FROM dbo.T_Origens_Pagto WHERE Id_Origem_Pagto = @Origem)
            THROW 51000, ''Configure uma origem de pagamento IAP valida para a reserva.'', 1;
        IF NULLIF(LTRIM(RTRIM(@Procedencia)), '''') IS NULL
            THROW 51000, ''Configure a procedencia IAP da Unimed para a reserva.'', 1;
        IF @Medico < 0 OR (@Medico > 0 AND NOT EXISTS (SELECT 1 FROM dbo.T_Medicos WHERE No_Medico = @Medico))
            THROW 51000, ''O codigo do medico configurado nao existe no IAP.'', 1;

        DECLARE @Payload nvarchar(max), @Descricao nvarchar(100), @Atual int;
        SELECT @Payload = Payload FROM dbo.T_Unimed_Recebimentos WITH (UPDLOCK, HOLDLOCK)
        WHERE IdRecebimento = @Id AND NoPaciente = @Paciente AND @Paciente > 0;
        IF @Payload IS NULL OR NOT EXISTS (SELECT 1 FROM dbo.T_Pacientes WHERE No_Paciente = @Paciente)
            THROW 51000, ''Confirme o paciente deste recebimento e atualize a consulta.'', 1;
        SELECT @Descricao = Descricao FROM dbo.T_Unimed_Itens
        WHERE IdRecebimento = @Id AND IdItem = @Item;
        IF @Descricao IS NULL
            THROW 51000, ''Item nao localizado neste recebimento.'', 1;
        SELECT @Atual = COUNT(*) FROM dbo.T_Unimed_Exames_Vinculo WHERE IdItem = @Item;
        IF @Atual > @Quantidade
            THROW 51000, ''O item ja tem mais exames vinculados que o total informado.'', 1;

        IF @Atual < @Quantidade
        BEGIN
            DECLARE @Hoje date = CONVERT(date, GETDATE());
            DECLARE @Ano smallint = YEAR(@Hoje), @Restantes int = @Quantidade - @Atual;
            DECLARE @Lote int, @Inicio int, @Fim int, @Numero int, @Exame nvarchar(9);
            DECLARE @Clinicos nvarchar(max) = CONCAT(
                N''Item: '', @Descricao,
                CONCAT(NCHAR(13), NCHAR(10), N''Procedimento: '', JSON_VALUE(@Payload, ''$.procedimento'')),
                CONCAT(NCHAR(13), NCHAR(10), N''Material: '', JSON_VALUE(@Payload, ''$.naturezaMaterial'')),
                CONCAT(NCHAR(13), NCHAR(10), N''Diagnostico: '', JSON_VALUE(@Payload, ''$.diagnostico'')),
                CONCAT(NCHAR(13), NCHAR(10), N''Diagnostico clinico: '', JSON_VALUE(@Payload, ''$.diagnosticoCli'')),
                CONCAT(NCHAR(13), NCHAR(10), N''Relatorio clinico: '', JSON_VALUE(@Payload, ''$.relatorioCli''))
            );
            -- O alocador compartilhado aceita de 1 a 500 numeros por chamada.
            WHILE @Restantes > 0
            BEGIN
                SET @Lote = CASE WHEN @Restantes > 500 THEN 500 ELSE @Restantes END;
                SET @Inicio = NULL;
                SET @Fim = NULL;
                EXEC dbo.Web_Integracao_AlocarFaixa
                    @Prefixo = ''B'', @Ano = @Ano, @Quantidade = @Lote,
                    @Inicio = @Inicio OUTPUT, @Fim = @Fim OUTPUT;
                IF @Inicio IS NULL OR @Fim IS NULL OR @Inicio < 1 OR @Fim > 999999
                   OR @Fim - @Inicio + 1 <> @Lote
                    THROW 51000, ''O alocador compartilhado retornou uma faixa invalida.'', 1;

                SET @Numero = @Inicio;
                WHILE @Numero <= @Fim
                BEGIN
                    SET @Exame = dbo.fn_Web_IAP_FormataIdExame(''B'', @Ano, @Numero);
                    IF @Exame IS NULL
                        THROW 51000, ''O formatador compartilhado retornou um ID_EXAME invalido.'', 1;

                    INSERT dbo.T_Exames
                        (Id_Exame, No_Paciente, Data_Exame, No_Tipo_Exame, No_Medico, Tipo_Convenio,
                         Laudo_Pronto, Laudo_Liberado, Data_Entrada, Procedencia, Local_Entrega)
                    VALUES (@Exame, @Paciente, @Hoje, 3, @Medico, @Origem, 0, 0, @Hoje, @Procedencia, ''Internet'');
                    INSERT dbo.T_Exames_Anato (Id_Exame, Dados_Clinicos, Id_Relatorio)
                    VALUES (@Exame, @Clinicos, 9);
                    INSERT dbo.T_Unimed_Exames_Vinculo (IdExame, IdItem, Usuario)
                    VALUES (@Exame, @Item, @Usuario);
                    SET @Numero += 1;
                END;
                SET @Restantes -= @Lote;
            END;
        END;

        COMMIT;
    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK;
        THROW;
    END CATCH;
END;');
COMMIT;
