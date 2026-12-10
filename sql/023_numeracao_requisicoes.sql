IF DB_NAME()<>N'EXAMES2026' THROW 51200,'Selecione EXAMES2026 na homologacao.',1;
SET XACT_ABORT ON;
BEGIN TRANSACTION;
IF OBJECT_ID('dbo.IntegradorNumeroReq') IS NULL
BEGIN
 CREATE TABLE dbo.IntegradorNumeroReq(numero bigint IDENTITY PRIMARY KEY, origem int NOT NULL,pedido bigint NOT NULL, UNIQUE(origem,pedido));
 SET IDENTITY_INSERT dbo.IntegradorNumeroReq ON;
 INSERT dbo.IntegradorNumeroReq(numero,origem,pedido) SELECT id,-1,id FROM dbo.IntegradorReq;
 SET IDENTITY_INSERT dbo.IntegradorNumeroReq OFF;
 CREATE TABLE dbo.IntegradorNumeroFrasco(numero bigint IDENTITY PRIMARY KEY,requisicao bigint NOT NULL REFERENCES dbo.IntegradorNumeroReq(numero),
 chave bigint NOT NULL,seq int NOT NULL,UNIQUE(requisicao,chave), UNIQUE(requisicao,seq));
END;
IF OBJECT_ID('dbo.IntegradorMaterialManual') IS NULL
BEGIN
 CREATE TABLE dbo.IntegradorMaterialManual(pedido bigint NOT NULL REFERENCES dbo.IntegradorReq(id),seq int NOT NULL,
 item bigint NOT NULL UNIQUE,frasco bigint NOT NULL UNIQUE REFERENCES dbo.IntegradorNumeroFrasco(numero), descricao nvarchar(500) NOT NULL,
 exame nvarchar(9) NULL,ativo bit NOT NULL DEFAULT 1,PRIMARY KEY(pedido,seq));
 CREATE UNIQUE INDEX UX_MaterialExame ON dbo.IntegradorMaterialManual(exame) WHERE exame IS NOT NULL;
 CREATE TABLE dbo.IntegradorDocDestino(doc uniqueidentifier NOT NULL REFERENCES dbo.IntegradorReqDoc(id),exame nvarchar(9) NOT NULL,
 id_doc numeric(18) NOT NULL, PRIMARY KEY(doc,exame));
END;
IF OBJECT_ID('dbo.IntegradorTasyMaterial') IS NULL CREATE TABLE dbo.IntegradorTasyMaterial(
 origem int NOT NULL,sequencia bigint NOT NULL,item bigint NOT NULL,chave bigint NOT NULL,PRIMARY KEY(origem,item));
CREATE TABLE #origens(origem int,pedido bigint,chave bigint,PRIMARY KEY(origem,pedido,chave));
INSERT #origens SELECT -1,id,1 FROM dbo.IntegradorReq;
INSERT #origens SELECT id_origem_int,id_item_pedido,id_item_pedido FROM dbo.t_pedidos_ame2 WHERE id_origem_int IS NOT NULL AND id_item_pedido IS NOT NULL;
INSERT #origens SELECT i.origem,i.pedido,i.item_legado FROM dbo.IntegradorPedidoItem i JOIN dbo.t_config_integracoes c ON c.id_origem_int=i.origem WHERE ISNULL(c.NOME_SISTEMA,'')<>'MANUAL WEB' AND NOT EXISTS(SELECT 1 FROM #origens o WHERE o.origem=i.origem AND o.pedido=i.pedido AND o.chave=i.item_legado);
IF OBJECT_ID('dbo.IntegradorFilaTasy','V') IS NOT NULL EXEC(N'
 ;WITH faltam AS (SELECT v.*,ROW_NUMBER() OVER(PARTITION BY v.id_origem_int,v.sequencia_id ORDER BY v.id_item_pedido%2,v.id_item_pedido) pos
 FROM dbo.IntegradorFilaTasy v WHERE NOT EXISTS(SELECT 1 FROM dbo.IntegradorTasyMaterial t WHERE t.origem=v.id_origem_int AND t.item=v.id_item_pedido))
 INSERT dbo.IntegradorTasyMaterial SELECT x.id_origem_int,x.sequencia_id,x.id_item_pedido,
 CASE WHEN x.pos=1 AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorFilaTasy v JOIN dbo.IntegradorTasyMaterial t ON t.origem=v.id_origem_int AND t.item=v.id_item_pedido
 WHERE t.origem=x.id_origem_int AND t.chave=x.sequencia_id) THEN x.sequencia_id ELSE -x.id_item_pedido END FROM faltam x;
 INSERT #origens SELECT DISTINCT v.id_origem_int,v.pedido,t.chave FROM dbo.IntegradorFilaTasy v JOIN dbo.IntegradorTasyMaterial t ON t.origem=v.id_origem_int AND t.item=v.id_item_pedido;');
INSERT dbo.IntegradorNumeroReq(origem,pedido) SELECT DISTINCT o.origem,o.pedido FROM #origens o WHERE NOT EXISTS(SELECT 1 FROM dbo.IntegradorNumeroReq r WHERE r.origem=o.origem AND r.pedido=o.pedido);
INSERT dbo.IntegradorNumeroFrasco(requisicao,chave,seq)
 SELECT r.numero,o.chave,ISNULL((SELECT MAX(seq) FROM dbo.IntegradorNumeroFrasco WHERE requisicao=r.numero),0)+ROW_NUMBER() OVER(PARTITION BY r.numero ORDER BY o.chave)
 FROM #origens o JOIN dbo.IntegradorNumeroReq r ON r.origem=o.origem AND r.pedido=o.pedido
 WHERE NOT EXISTS(SELECT 1 FROM dbo.IntegradorNumeroFrasco f WHERE f.requisicao=r.numero AND f.chave=o.chave);
INSERT dbo.IntegradorMaterialManual(pedido,seq,item,frasco,descricao,exame)
 SELECT r.id,1,r.id,f.numero,COALESCE(JSON_VALUE(r.dados,'$.material'),''),r.exame FROM dbo.IntegradorReq r
 JOIN dbo.IntegradorNumeroReq n ON n.origem=-1 AND n.pedido=r.id JOIN dbo.IntegradorNumeroFrasco f ON f.requisicao=n.numero AND f.chave=1
 WHERE NOT EXISTS(SELECT 1 FROM dbo.IntegradorMaterialManual m WHERE m.pedido=r.id);
INSERT dbo.IntegradorDocDestino SELECT d.id,r.exame,d.id_doc FROM dbo.IntegradorReqDoc d JOIN dbo.IntegradorReq r ON r.id=d.pedido
 WHERE d.id_doc IS NOT NULL AND r.exame IS NOT NULL AND NOT EXISTS(SELECT 1 FROM dbo.IntegradorDocDestino x WHERE x.doc=d.id);
DROP TABLE #origens;
EXEC(N'CREATE OR ALTER VIEW dbo.IntegradorFilaManual AS
 SELECT r.origem id_origem_int,f.item id_item_pedido,r.id pedido,r.id codigo_pai,f.seq codigo,r.id atendimento,
 JSON_VALUE(r.dados,''$.nome'') nm_paciente,CONVERT(date,JSON_VALUE(r.dados,''$.nascimento''),23) dt_nascimento,
 JSON_VALUE(r.dados,''$.cpf'') cpf,JSON_VALUE(r.dados,''$.celular'') celular,JSON_VALUE(r.dados,''$.sexo'') sexo,
 JSON_VALUE(r.dados,''$.medico'') nm_medico,f.descricao exame,JSON_VALUE(r.dados,''$.clinica'') observacao_pedido,
 CONVERT(datetime2,(r.criado AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') dt_pedido,
 CONVERT(datetime2,(r.importado AT TIME ZONE ''UTC'') AT TIME ZONE ''E. South America Standard Time'') integrador_recebido_em,
 0 integrador_fuso_incerto,r.paciente vinculo,CASE WHEN r.conferido=r.paciente AND r.paciente>0 THEN 1 ELSE 0 END iap_conferido,
 f.exame iap_id_exame,r.id prontuario,CASE WHEN z.item IS NOT NULL THEN ''CANCELADO'' END iap_status,0 iap_entregue,CAST(NULL AS datetime2) iap_data_entrega
 FROM dbo.IntegradorReq r JOIN dbo.IntegradorMaterialManual f ON r.id=f.pedido AND f.ativo=1 LEFT JOIN dbo.IntegradorPedidoCancelado z ON z.origem=r.origem AND z.item=f.item WHERE r.importado IS NOT NULL');
COMMIT;
