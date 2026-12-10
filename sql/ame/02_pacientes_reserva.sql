-- Vínculos e reserva por item. Definições homologadas nos scripts 011 e 012 do IAP Web.
-- Pedidos legados sem id_item_pedido não são identificadores importáveis.
-- Não excluir/alterar essas linhas; garantir unicidade dos IDs efetivos.
IF EXISTS(
 SELECT 1 FROM dbo.t_pedidos_ame2
 WHERE id_item_pedido IS NOT NULL
 GROUP BY id_origem_int,id_item_pedido HAVING COUNT_BIG(*)>1)
 THROW 51123,N'Existem itens AME com id_item_pedido preenchido e duplicado na mesma integração. Corrija antes.',1;
IF NOT EXISTS(SELECT 1 FROM sys.indexes
 WHERE object_id=OBJECT_ID(N'dbo.t_pedidos_ame2')
   AND name=N'UX_Web_AME_Integracao_Pedido')
 CREATE UNIQUE INDEX UX_Web_AME_Integracao_Pedido
 ON dbo.t_pedidos_ame2(id_origem_int,id_item_pedido)
 WHERE id_item_pedido IS NOT NULL;
/*
 ATENÇÃO: o Delphi permite associar manualmente o mesmo ID_EXAME a pedidos
 distintos (SpeedButton22Click), inclusive em uma mesma integração.
 Portanto iap_id_exame é vínculo N:1, NÃO chave única. Não apagar nem
 alterar vínculos históricos para instalar esta procedure.
 A unicidade dos novos ID_EXAME é garantida por T_Exames/AlocarFaixa.
*/
-- Nenhum índice sobre iap_id_exame é obrigatório para a reserva.
-- Preserva os índices existentes e evita falha em esquemas legados.

GO
IF OBJECT_ID(N'dbo.Web_Integracao_Salutem_Auditoria',N'U') IS NULL
BEGIN
 CREATE TABLE dbo.Web_Integracao_Salutem_Auditoria(
  Id bigint IDENTITY(1,1) NOT NULL PRIMARY KEY,
  IntegracaoId int NOT NULL,
  IdItemPedido bigint NOT NULL,
  IdExame nvarchar(9) NOT NULL,
  Usuario nvarchar(20) NOT NULL,
  DataUtc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
  Operacao nvarchar(32) NOT NULL,
  CONSTRAINT CK_Web_Integracao_Salutem_Operacao
   CHECK(Operacao IN (N'RESERVA'))
 );
 CREATE INDEX IX_Web_Integracao_Salutem_Auditoria_Pedido
 ON dbo.Web_Integracao_Salutem_Auditoria(IntegracaoId,IdItemPedido,DataUtc DESC);
END;
GO
IF OBJECT_ID(N'dbo.Web_Salutem_PacienteVinculo',N'U') IS NULL
BEGIN
 CREATE TABLE dbo.Web_Salutem_PacienteVinculo
 (
  IntegracaoId int NOT NULL,
  IdItemPedido bigint NOT NULL,
  NoPaciente int NOT NULL,
  Usuario nvarchar(20) NOT NULL,
  Origem nvarchar(20) NOT NULL,
  DataAtualizacaoUtc datetime2(3) NOT NULL
   CONSTRAINT DF_WebSalPaciente_Data DEFAULT SYSUTCDATETIME(),
  CONSTRAINT PK_Web_Salutem_PacienteVinculo PRIMARY KEY(IntegracaoId,IdItemPedido),
  CONSTRAINT FK_Web_Salutem_PacienteVinculo_Paciente FOREIGN KEY(NoPaciente)
   REFERENCES dbo.T_Pacientes(No_Paciente),
  CONSTRAINT CK_WebSalPaciente_Origem CHECK(Origem IN(N'SELECAO',N'CADASTRO'))
 );
 CREATE INDEX IX_Web_Salutem_PacienteVinculo_Paciente
 ON dbo.Web_Salutem_PacienteVinculo(NoPaciente);
END;
IF OBJECT_ID(N'dbo.Web_Salutem_PacienteAuditoria',N'U') IS NULL
BEGIN
 CREATE TABLE dbo.Web_Salutem_PacienteAuditoria
 (
  Id bigint IDENTITY(1,1) PRIMARY KEY,
  IntegracaoId int NOT NULL,
  IdItemPedido bigint NOT NULL,
  NoPaciente int NOT NULL,
  NoPacienteAnterior int NULL,
  Usuario nvarchar(20) NOT NULL,
  Operacao nvarchar(20) NOT NULL,
  Justificativa nvarchar(300) NULL,
  DataUtc datetime2(3) NOT NULL
   CONSTRAINT DF_WebSalPacienteAud_Data DEFAULT SYSUTCDATETIME()
 );
 CREATE INDEX IX_Web_Salutem_PacienteAuditoria_Item
 ON dbo.Web_Salutem_PacienteAuditoria(IntegracaoId,IdItemPedido,DataUtc DESC);
END;
GO

CREATE OR ALTER PROCEDURE dbo.Web_Salutem_AssociarPaciente
 @IntegracaoId int,@IdItemPedido bigint,@NoPaciente int,
 @Usuario nvarchar(20),@Justificativa nvarchar(300)=NULL
WITH EXECUTE AS OWNER
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 IF @IntegracaoId<=0 OR @IdItemPedido<=0 OR @NoPaciente<=0
  THROW 51201,N'Identificadores inválidos para associação.',1;
 IF NULLIF(LTRIM(RTRIM(@Usuario)),N'') IS NULL
  THROW 51202,N'Usuário de conferência obrigatório.',1;
 IF NOT EXISTS (
  SELECT 1 FROM dbo.T_Usuarios
  WHERE Id_Usuario=@Usuario AND ativo=1 AND ISNULL(trocar_senha,0)=0
    AND (ISNULL(p_reserva_exame,0)=1 OR ISNULL(P_supervisao_adm,0)=1
         OR ISNULL(P_Administracao_Usuarios,0)=1))
  THROW 51208,N'Usuário não autorizado a associar pacientes.',1;
 DECLARE @NomeAme nvarchar(150),@NascAme date,
         @NomePaciente nvarchar(80),@NascPaciente date,
         @Anterior int=NULL,@Reservado nvarchar(9);
 BEGIN TRY
  BEGIN TRAN;
  SELECT @NomeAme=nm_paciente,@NascAme=CONVERT(date,dt_nascimento),
         @Reservado=iap_id_exame
  FROM dbo.t_pedidos_ame2 WITH (UPDLOCK,HOLDLOCK)
  WHERE id_origem_int=@IntegracaoId AND id_item_pedido=@IdItemPedido
   AND ISNULL(iap_entregue,0)=0 AND iap_data_entrega IS NULL AND iap_status IS NULL;
  IF @@ROWCOUNT<>1 THROW 51203,N'Pedido indisponível para associação.',1;
  IF NULLIF(LTRIM(RTRIM(@Reservado)),N'') IS NOT NULL
   THROW 51204,N'Pedido já reservado; não é possível trocar o paciente.',1;
  SELECT @NomePaciente=Nome_Paciente,@NascPaciente=CONVERT(date,Data_Nascimento)
  FROM dbo.T_Pacientes WHERE No_Paciente=@NoPaciente;
  IF @@ROWCOUNT<>1 THROW 51205,N'Paciente não existe no cadastro IAP.',1;
  IF (@NascAme IS NULL OR @NascPaciente IS NULL OR @NascAme<>@NascPaciente
      OR LTRIM(RTRIM(@NomeAme)) COLLATE Latin1_General_CI_AI <>
         LTRIM(RTRIM(@NomePaciente)) COLLATE Latin1_General_CI_AI)
    AND NULLIF(LTRIM(RTRIM(@Justificativa)),N'') IS NULL
     THROW 51206,N'Nome ou nascimento diferente: forneça justificativa da conferência.',1;
  SELECT @Anterior=NoPaciente FROM dbo.Web_Salutem_PacienteVinculo WITH (UPDLOCK,HOLDLOCK)
  WHERE IntegracaoId=@IntegracaoId AND IdItemPedido=@IdItemPedido;
  IF @Anterior=@NoPaciente
  BEGIN
    COMMIT TRAN;
    SELECT @NoPaciente AS NoPaciente,CONVERT(bit,0) AS Alterado;
    RETURN;
  END;
  IF @Anterior IS NOT NULL
  BEGIN
    IF NULLIF(LTRIM(RTRIM(@Justificativa)),N'') IS NULL
      THROW 51207,N'Troca de paciente exige justificativa.',1;
    UPDATE dbo.Web_Salutem_PacienteVinculo
    SET NoPaciente=@NoPaciente,Usuario=@Usuario,Origem=N'SELECAO',
        DataAtualizacaoUtc=SYSUTCDATETIME()
    WHERE IntegracaoId=@IntegracaoId AND IdItemPedido=@IdItemPedido;
  END
  ELSE
    INSERT dbo.Web_Salutem_PacienteVinculo(IntegracaoId,IdItemPedido,NoPaciente,Usuario,Origem)
    VALUES(@IntegracaoId,@IdItemPedido,@NoPaciente,@Usuario,N'SELECAO');
  INSERT dbo.Web_Salutem_PacienteAuditoria
   (IntegracaoId,IdItemPedido,NoPaciente,NoPacienteAnterior,Usuario,Operacao,Justificativa)
   VALUES(@IntegracaoId,@IdItemPedido,@NoPaciente,@Anterior,@Usuario,N'SELECAO',@Justificativa);
  -- Troca/seleção exige uma nova conferência do operador.
  UPDATE dbo.t_pedidos_ame2 SET iap_conferido=0,
    iap_data_conf=NULL,iap_resp_conferencia=NULL
  WHERE id_origem_int=@IntegracaoId AND id_item_pedido=@IdItemPedido;
  COMMIT TRAN;
  SELECT @NoPaciente AS NoPaciente,CONVERT(bit,1) AS Alterado;
 END TRY
 BEGIN CATCH
   IF @@TRANCOUNT>0 ROLLBACK TRAN;
   THROW;
 END CATCH
END;
GO

CREATE OR ALTER PROCEDURE dbo.Web_Salutem_CadastrarPaciente
 @IntegracaoId int,@IdItemPedido bigint,@Usuario nvarchar(20),
 @Nome nvarchar(80),@Nascimento date,@Sexo tinyint,
 @CPF nvarchar(20)=NULL,@Telefone nvarchar(20)=NULL,@Celular nvarchar(20)=NULL,
 @Email nvarchar(150)=NULL,@Cidade nvarchar(50)=NULL,
 @Endereco nvarchar(120)=NULL,@Cep nvarchar(15)=NULL,@Estado nvarchar(2)=NULL,
 @Justificativa nvarchar(300)=NULL
WITH EXECUTE AS OWNER
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 IF @IntegracaoId<=0 OR @IdItemPedido<=0 OR NULLIF(LTRIM(RTRIM(@Usuario)),N'') IS NULL
  THROW 51211,N'Pedido ou usuário inválido.',1;
 IF NOT EXISTS (
  SELECT 1 FROM dbo.T_Usuarios
  WHERE Id_Usuario=@Usuario AND ativo=1 AND ISNULL(trocar_senha,0)=0
    AND (ISNULL(p_reserva_exame,0)=1 OR ISNULL(P_supervisao_adm,0)=1
         OR ISNULL(P_Administracao_Usuarios,0)=1))
  THROW 51221,N'Usuário não autorizado a cadastrar pacientes.',1;
 SET @Nome=LTRIM(RTRIM(@Nome));
 IF @Nome IS NULL OR LEN(@Nome)<3 OR @Nascimento IS NULL OR
    @Nascimento<'19000101' OR @Nascimento>CONVERT(date,GETDATE())
  THROW 51212,N'Nome e nascimento válidos são obrigatórios.',1;
 IF @Sexo NOT IN(1,2) OR @Sexo IS NULL
  THROW 51213,N'Sexo obrigatório (1 feminino, 2 masculino).',1;
 DECLARE @NomeAme nvarchar(150),@NascAme date,@Reservado nvarchar(9),
         @Id int,@Recurso nvarchar(255),@Lock int;
 BEGIN TRY
  BEGIN TRAN;
  SELECT @NomeAme=nm_paciente,@NascAme=CONVERT(date,dt_nascimento),
         @Reservado=iap_id_exame
  FROM dbo.t_pedidos_ame2 WITH (UPDLOCK,HOLDLOCK)
  WHERE id_origem_int=@IntegracaoId AND id_item_pedido=@IdItemPedido
    AND ISNULL(iap_entregue,0)=0 AND iap_data_entrega IS NULL AND iap_status IS NULL;
  IF @@ROWCOUNT<>1 THROW 51214,N'Pedido não está disponível para cadastro.',1;
  IF NULLIF(LTRIM(RTRIM(@Reservado)),N'') IS NOT NULL
   THROW 51215,N'O pedido já foi reservado.',1;
  IF EXISTS(SELECT 1 FROM dbo.Web_Salutem_PacienteVinculo WITH(UPDLOCK,HOLDLOCK)
    WHERE IntegracaoId=@IntegracaoId AND IdItemPedido=@IdItemPedido)
   THROW 51216,N'Pedido já associado a um paciente: confirme antes de cadastrar.',1;

  IF (@NascAme IS NULL OR @NascAme<>@Nascimento
   OR LTRIM(RTRIM(@NomeAme)) COLLATE Latin1_General_CI_AI <>
      @Nome COLLATE Latin1_General_CI_AI)
    AND NULLIF(LTRIM(RTRIM(@Justificativa)),N'') IS NULL
   THROW 51217,N'Dados do cadastro divergem do AME: forneça justificativa.',1;

  SET @Recurso=N'SALUTEM_CAD_'+
    CONVERT(nvarchar(8),@Nascimento,112)+N'_'+@Nome;
  EXEC @Lock=sys.sp_getapplock @Resource=@Recurso,
   @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=15000;
  IF @Lock<0 THROW 51218,N'Cadastro concorrente em andamento.',1;
  -- Nunca crie um homônimo com mesmo nascimento automaticamente.
  IF EXISTS(SELECT 1 FROM dbo.T_Pacientes WITH(UPDLOCK,HOLDLOCK)
    WHERE Nome_Paciente COLLATE Latin1_General_CI_AI = @Nome COLLATE Latin1_General_CI_AI
     AND Data_Nascimento>=@Nascimento AND Data_Nascimento<DATEADD(day,1,@Nascimento))
    THROW 51219,N'Paciente já cadastrado com mesmo nome e nascimento. Selecione o cadastro existente.',1;
  -- Evitar duplicatas por CPF com ou sem máscara (000.000.000-00).
  IF NULLIF(LTRIM(RTRIM(@CPF)),N'') IS NOT NULL AND EXISTS(
    SELECT 1 FROM dbo.T_Pacientes WITH(UPDLOCK,HOLDLOCK)
    WHERE REPLACE(REPLACE(REPLACE(ISNULL(CPF,N''),N'.',N''),N'-',N''),N' ',N'')
        = REPLACE(REPLACE(REPLACE(@CPF,N'.',N''),N'-',N''),N' ',N''))
    THROW 51220,N'CPF já cadastrado. Localize e selecione o paciente existente.',1;

  INSERT dbo.T_Pacientes(Nome_Paciente,Data_Nascimento,
    Representa_Idade,Raca,Sexo,CPF,Telefone,CELULAR,EMAIL,Cidade,
    ENDERECO,CEP,ESTADO,CADASTRADO_POR,DATA_CADASTRO)
  VALUES(@Nome,@Nascimento,0,0,@Sexo,
    NULLIF(LTRIM(RTRIM(@CPF)),N''),NULLIF(LTRIM(RTRIM(@Telefone)),N''),
    NULLIF(LTRIM(RTRIM(@Celular)),N''),NULLIF(LTRIM(RTRIM(@Email)),N''),
    NULLIF(LTRIM(RTRIM(@Cidade)),N''),NULLIF(LTRIM(RTRIM(@Endereco)),N''),
    NULLIF(LTRIM(RTRIM(@Cep)),N''),NULLIF(LTRIM(RTRIM(@Estado)),N''),
    @Usuario,GETDATE());
  SET @Id=CONVERT(int,SCOPE_IDENTITY());
  INSERT dbo.Web_Salutem_PacienteVinculo(IntegracaoId,IdItemPedido,NoPaciente,Usuario,Origem)
   VALUES(@IntegracaoId,@IdItemPedido,@Id,@Usuario,N'CADASTRO');
  INSERT dbo.Web_Salutem_PacienteAuditoria
   (IntegracaoId,IdItemPedido,NoPaciente,Usuario,Operacao,Justificativa)
   VALUES(@IntegracaoId,@IdItemPedido,@Id,@Usuario,N'CADASTRO',@Justificativa);
  UPDATE dbo.t_pedidos_ame2
   SET iap_conferido=0,iap_data_conf=NULL,iap_resp_conferencia=NULL
   WHERE id_origem_int=@IntegracaoId AND id_item_pedido=@IdItemPedido;
  COMMIT TRAN;
  SELECT @Id AS NoPaciente, CONVERT(bit,1) AS Criado;
 END TRY
 BEGIN CATCH
  IF @@TRANCOUNT>0 ROLLBACK TRAN;
  THROW;
 END CATCH
END;
GO

-- Atualiza a reserva AME para considerar paciente selecionado explicitamente.
CREATE OR ALTER PROCEDURE dbo.Web_Integracao_ReservarSalutem
 @IntegracaoId int,
 @ItensXml xml,
 @Usuario nvarchar(20)
WITH EXECUTE AS OWNER
AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 -- XML evita OPENJSON (compatibilidade 130+) e TRY_CONVERT (110+).
 -- A API produz <itens><id>123</id>...</itens> após validar cada ID.
 IF @IntegracaoId IS NULL OR @IntegracaoId<=0 OR
    @ItensXml IS NULL OR @ItensXml.exist('/itens')<>1
    THROW 51130,N'Integração ou lista de pedidos inválida.',1;
 IF @Usuario IS NULL OR NULLIF(LTRIM(RTRIM(@Usuario)),N'') IS NULL
    OR LEN(@Usuario)>20 THROW 51131,N'Usuário inválido.',1;

 DECLARE @Raw TABLE(NumeroTexto nvarchar(64) NOT NULL);
 INSERT @Raw(NumeroTexto)
 SELECT x.n.value('(text())[1]','nvarchar(64)')
 FROM @ItensXml.nodes('/itens/id') AS x(n);

 IF (SELECT COUNT_BIG(*) FROM @Raw) NOT BETWEEN 1 AND 500
    THROW 51133,N'Selecione entre 1 e 500 pedidos por lote.',1;
 IF EXISTS (SELECT 1 FROM @Raw
     WHERE NumeroTexto=N'' OR LEN(NumeroTexto)>18
       OR NumeroTexto COLLATE Latin1_General_100_BIN2 LIKE N'%[^0-9]%')
    THROW 51132,N'Lista contém identificadores inválidos.',1;
 IF EXISTS (SELECT 1 FROM @Raw WHERE CONVERT(bigint,NumeroTexto)<=0)
    THROW 51132,N'IDs de pedido devem ser maiores que zero.',1;
 IF (SELECT COUNT_BIG(*) FROM @Raw) <>
    (SELECT COUNT_BIG(DISTINCT CONVERT(bigint,NumeroTexto)) FROM @Raw)
    THROW 51134,N'Itens repetidos na seleção.',1;

 DECLARE @Selected TABLE(IdItemPedido bigint NOT NULL PRIMARY KEY);
 INSERT @Selected(IdItemPedido)
 SELECT CONVERT(bigint,NumeroTexto) FROM @Raw;

 DECLARE @Work TABLE(
    IdItemPedido bigint NOT NULL PRIMARY KEY,
    IdExame nvarchar(9) NULL,
    NoPaciente int NULL,
    DtPedido date NULL,
    Observacao nvarchar(max) NULL,
    Pacientes bigint NULL,
    Conferido bit NOT NULL,
    Entregue bit NOT NULL,
    IapStatus nvarchar(200) NULL,
    Exame nvarchar(255) NULL
 );
 DECLARE @Inicio int,@Fim int,@Atual int,@Novos int,
    @YY char(2),@Ano smallint=YEAR(GETDATE()),
    @Id nvarchar(9),@Item bigint,@Paciente int,
    @Dt date,@Obs nvarchar(max),@Numero int,@Lock int,
    @Origem int=0,@Procedencia nvarchar(200)=N'',@Recurso nvarchar(255);
 IF @Ano <2026 OR @Ano>2099 THROW 51135,N'Ano da numeração fora do intervalo.',1;
 BEGIN TRY
  BEGIN TRANSACTION;
  IF NOT EXISTS (
    SELECT 1 FROM dbo.T_Usuarios WITH (UPDLOCK,HOLDLOCK)
    WHERE Id_Usuario=@Usuario AND ativo=1 AND ISNULL(trocar_senha,0)=0
      AND (ISNULL(p_reserva_exame,0)=1 OR ISNULL(P_supervisao_adm,0)=1
           OR ISNULL(P_Administracao_Usuarios,0)=1))
    THROW 51136,N'Usuário sem permissão de reserva.',1;

  SELECT @Origem=ISNULL(CONVERT(int,origem),0),
         @Procedencia=ISNULL(CONVERT(nvarchar(200),procedencia),N'')
  FROM dbo.t_config_integracoes WITH (HOLDLOCK)
  WHERE id_origem_int=@IntegracaoId;
  IF @@ROWCOUNT<>1 THROW 51137,N'Integração não localizada ou ambígua.',1;

  SET @Recurso=N'SALUTEM_RESERVA_'+CONVERT(nvarchar(12),@IntegracaoId);
  EXEC @Lock=sys.sp_getapplock @Resource=@Recurso,
       @LockMode='Exclusive',@LockOwner='Transaction',@LockTimeout=15000;
  IF @Lock<0 THROW 51138,N'Outra reserva desta integração está em andamento.',1;

  INSERT @Work(IdItemPedido,IdExame,NoPaciente,DtPedido,Observacao,
               Pacientes,Conferido,Entregue,IapStatus,Exame)
  SELECT p.id_item_pedido,NULLIF(LTRIM(RTRIM(p.iap_id_exame)),N''),
         COALESCE(v.NoPaciente,matched.NoPaciente),CONVERT(date,p.dt_pedido),
         CONVERT(nvarchar(max),p.observacao_pedido),
         CASE WHEN v.NoPaciente IS NOT NULL THEN CONVERT(bigint,1)
              ELSE matched.Quantidade END,ISNULL(p.iap_conferido,0),
         CASE WHEN p.iap_data_entrega IS NOT NULL THEN 1 ELSE ISNULL(p.iap_entregue,0) END,p.iap_status,p.exame
  FROM @Selected s
  JOIN dbo.t_pedidos_ame2 p WITH (UPDLOCK,HOLDLOCK)
   ON p.id_origem_int=@IntegracaoId AND p.id_item_pedido=s.IdItemPedido
  LEFT JOIN dbo.Web_Salutem_PacienteVinculo v WITH (HOLDLOCK)
   ON v.IntegracaoId=@IntegracaoId AND v.IdItemPedido=s.IdItemPedido
  OUTER APPLY (
    SELECT COUNT_BIG(*) Quantidade,MAX(pac.No_Paciente) NoPaciente
    FROM dbo.T_Pacientes pac
    WHERE LTRIM(RTRIM(pac.Nome_Paciente)) COLLATE Latin1_General_CI_AI =
          LTRIM(RTRIM(p.nm_paciente)) COLLATE Latin1_General_CI_AI
      AND CONVERT(date,pac.Data_Nascimento)=CONVERT(date,p.dt_nascimento)
  ) matched;

  IF (SELECT COUNT(*) FROM @Work)<>(SELECT COUNT(*) FROM @Selected)
   THROW 51139,N'Um ou mais pedidos não existem na integração selecionada.',1;
  IF EXISTS(SELECT 1 FROM @Work WHERE Entregue=1 OR IapStatus IS NOT NULL)
   THROW 51140,N'Pedido já entregue ou em fluxo de envio. Reserva bloqueada.',1;
  IF EXISTS(SELECT 1 FROM @Work WHERE Conferido=0)
   THROW 51141,N'Confirme todos os pedidos antes de reservar.',1;
  IF EXISTS(SELECT 1 FROM @Work WHERE Pacientes<>1 OR ISNULL(NoPaciente,0)=0)
   THROW 51142,N'Paciente ausente ou ambíguo. Confira nome e nascimento antes de reservar.',1;
  IF EXISTS(SELECT 1 FROM @Work
      WHERE Exame=N'IMUNOHISTOQUÍMICO (IAP)')
   THROW 51143,N'Pedidos de imuno-histoquímica não fazem parte desta reserva.',1;

  -- Idempotência: se a operação foi confirmada, o mesmo pedido conserva o ID.
  IF EXISTS(
     SELECT 1 FROM @Work w
     LEFT JOIN dbo.T_Exames e ON e.Id_Exame=w.IdExame
     LEFT JOIN dbo.T_Arq_Exames a ON a.Id_Exame=w.IdExame
     WHERE w.IdExame IS NOT NULL
       AND (COALESCE(e.No_Paciente,a.No_Paciente,0)<>w.NoPaciente))
   THROW 51144,N'Um pedido vinculado possui exame/paciente inconsistente.',1;

  SELECT @Novos=COUNT(*) FROM @Work WHERE IdExame IS NULL;
  IF @Novos>0
  BEGIN
   EXEC dbo.Web_Integracao_AlocarFaixa
     @Prefixo='B',@Ano=@Ano,@Quantidade=@Novos,@Inicio=@Inicio OUTPUT,@Fim=@Fim OUTPUT;
   SET @YY=RIGHT('0'+CONVERT(varchar(2),@Ano%100),2);
   SET @Numero=@Inicio;
   DECLARE itens CURSOR LOCAL FAST_FORWARD FOR
     SELECT IdItemPedido,NoPaciente,DtPedido,Observacao FROM @Work
     WHERE IdExame IS NULL ORDER BY IdItemPedido;
   OPEN itens;
   FETCH NEXT FROM itens INTO @Item,@Paciente,@Dt,@Obs;
   WHILE @@FETCH_STATUS=0
   BEGIN
    SET @Id=N'B'+@YY+
      CASE WHEN @Ano>=2027 OR @Numero>99999
      THEN RIGHT('000000'+CONVERT(varchar(6),@Numero),6)
      ELSE RIGHT('00000'+CONVERT(varchar(6),@Numero),5) END;
    INSERT dbo.T_Exames(
      Id_Exame,No_Paciente,Data_Exame,No_Tipo_Exame,
      No_Medico,Tipo_Convenio,Laudo_Pronto,Laudo_Liberado,
      Data_Entrada,Procedencia,Local_Entrega)
    VALUES(@Id,@Paciente,@Dt,3,0,@Origem,0,0,GETDATE(),@Procedencia,N'Internet');

    INSERT dbo.T_Exames_Anato(Id_Exame,Dados_Clinicos,Id_Relatorio)
    VALUES(@Id,LOWER(ISNULL(@Obs,N'')),9);

    UPDATE dbo.t_pedidos_ame2 SET iap_id_exame=@Id
    WHERE id_origem_int=@IntegracaoId AND id_item_pedido=@Item
      AND NULLIF(LTRIM(RTRIM(iap_id_exame)),N'') IS NULL;
    IF @@ROWCOUNT<>1 THROW 51145,N'Pedido alterado durante reserva. Tudo revertido.',1;
    INSERT dbo.Web_Integracao_Salutem_Auditoria
      (IntegracaoId,IdItemPedido,IdExame,Usuario,Operacao)
    VALUES(@IntegracaoId,@Item,@Id,@Usuario,N'RESERVA');
    UPDATE @Work SET IdExame=@Id WHERE IdItemPedido=@Item;
    SET @Numero=@Numero+1;
    FETCH NEXT FROM itens INTO @Item,@Paciente,@Dt,@Obs;
   END;
   CLOSE itens;
   DEALLOCATE itens;
  END;
  COMMIT TRANSACTION;
  SELECT IdItemPedido,IdExame FROM @Work ORDER BY IdItemPedido;
 END TRY
 BEGIN CATCH
  IF CURSOR_STATUS('local','itens')>=0 CLOSE itens;
  IF CURSOR_STATUS('local','itens')>-3 DEALLOCATE itens;
  IF @@TRANCOUNT>0 ROLLBACK TRANSACTION;
  THROW;
 END CATCH
END;
GO
