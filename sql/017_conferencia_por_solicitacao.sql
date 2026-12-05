IF DB_NAME() <> N'EXAMES2026'
BEGIN
    RAISERROR(N'Selecione EXAMES2026 na instância de homologação.',16,1);
    RETURN;
END;
-- No fluxo anterior, retirar a última conferência individual deixava o cabeçalho conferido.
-- Respeitar a retirada explícita quando nenhum material preservou a conferência do paciente.
UPDATE p SET paciente_conferido=NULL, conferido_por=NULL, conferido_utc=NULL
FROM dbo.IntegradorPedido p
JOIN dbo.T_Unimed_Recebimentos r ON r.IdRecebimento=p.pedido AND r.NoPaciente=p.paciente_conferido
CROSS APPLY (SELECT TOP(1) h.item,h.acao FROM dbo.IntegradorPedidoConferencia h
    WHERE h.origem=p.origem AND h.pedido=p.pedido ORDER BY h.id DESC) ultima
WHERE ultima.item IS NOT NULL AND ultima.acao=N'CONFERÊNCIA RETIRADA'
  AND NOT EXISTS (SELECT 1 FROM dbo.IntegradorPedidoItem i
      WHERE i.origem=p.origem AND i.pedido=p.pedido AND i.paciente_conferido=p.paciente_conferido);
