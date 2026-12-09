"""Alocação compartilhada entre Sabin e Tasy dentro da transação de reserva."""

ALOCAR_E_CRIAR_FICHAS = """
        DECLARE @a int,@b int,@n int,@anterior int=0,@exam nvarchar(9);
        WHILE @restam>0
        BEGIN
            SET @a=NULL;
            SET @b=NULL;
            EXEC dbo.Web_Integracao_AlocarFaixa @Prefixo=@prefixo,@Ano=@ano,@Quantidade=@restam,@Inicio=@a OUTPUT,@Fim=@b OUTPUT;
            IF @a IS NULL OR @b IS NULL OR @a<=@anterior OR @b>999999 OR @b-@a+1<>@restam
                THROW 51201,'Faixa de numeracao invalida.',1;
            SET @anterior=@b;
            SET @n=@a;
            WHILE @n<=@b
            BEGIN
                SET @exam=dbo.fn_Web_IAP_FormataIdExame(@prefixo,@ano,@n);
                IF @exam IS NULL THROW 51201,'Numero de exame invalido.',1;
                IF NOT EXISTS(SELECT 1 FROM dbo.T_Exames WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=@exam)
                    AND NOT EXISTS(SELECT 1 FROM dbo.T_Arq_Exames WITH(UPDLOCK,HOLDLOCK) WHERE Id_Exame=@exam)
                BEGIN
                    INSERT @nums VALUES(@exam);
                    SET @restam=@restam-1;
                END;
                SET @n=@n+1;
            END;
        END;
        INSERT dbo.T_Exames(Id_Exame,No_Paciente,Data_Exame,No_Tipo_Exame,No_Medico,Tipo_Convenio,
            Procedencia,Local_Entrega,unidade_reserva,Data_Entrada,No_Convenio,Laudo_Pronto,Laudo_Liberado)
            SELECT exame,@pac,COALESCE(@data,GETDATE()),@tipo,@med,@pag,@proced,'Internet',@unidade,@entrada,@convenio,0,0 FROM @nums;
        INSERT dbo.T_Exames_Anato(Id_Exame,Dados_Clinicos,Id_Relatorio) SELECT exame,@clinica,9 FROM @nums;
"""
