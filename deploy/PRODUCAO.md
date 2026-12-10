# Instalação independente de produção

O serviço escuta em 127.0.0.1:7142. O portal da clínica fica em /integracao/requisicoes/ e o laboratório em /integracao/. Nenhum container ou rota do IAP Web é instalado. O laboratório entra com sua conta de T_Usuarios e recebe um cookie próprio. Uma conta com troca de senha pendente deve ser regularizada pelo administrador. A clínica continua usando INTERNET. O log central pode ser consultado por usuários com permissão de gerenciamento, supervisão ou administração.

1. No servidor com Docker Compose, clone o repositório. Crie um arquivo fora do Git a partir de deploy/producao.env.example, restrinja a leitura ao administrador e preencha a origem HTTPS e a conexão SQL. O domínio do certificado deve coincidir com PUBLIC_ORIGIN.
2. Confirme o backup e o catálogo EXAMES2026 **da instância pretendida**. As tabelas legadas, procedures de numeração/reserva, permissões do INTERNET e credenciais da pasta de documentos precisam estar configuradas. Na primeira instalação da base, revise as migrações 001–023 da pasta sql com o DBA em janela de manutenção. Para aplicar toda a base revisada no primeiro deploy, acrescente --instalar-base ao comando do passo 3. Elas incluem ajustes a dados legados e configurações de homologação. Por padrão, o instalador de produção aplica a 024 e não inicializa agendas ou dispara importações e envios.
3. Execute no clone:
   ```bash
   sudo bash deploy/producao.sh /etc/iap-integracao/producao.env
   ```
4. Instale um **vhost dedicado** com deploy/producao.nginx.example, ajustando domínio e certificado. Valide com nginx -t e recarregue o Nginx. O restante dos caminhos públicos, incluindo /api/auth e /api/medical, deve retornar 404.
5. Verifique com contas de teste a busca por requisição e exame, a cópia de anexos e o log. Nenhum link ou rota de laudo é publicado no portal da clínica. Os anexos enviados pela própria clínica continuam disponíveis para os usuários autorizados.

A implantação inicia a aplicação e o importador de documentos. O simulador Sabin e os agendadores de consulta e envio hospitalar ficam desligados neste perfil inicial. Preserve o volume de documentos e mantenha backup do SQL e dos arquivos.

A consulta ao PostgreSQL, a conferência, a identificação do paciente e a reserva Salutem são atendidas pela própria aplicação. Para habilitar gravações Salutem, configure Integracoes__PermitirOperacoesSalutem=true. A reserva também requer Integracoes__PermitirReservas=true e as procedures legadas de reserva e identificação instaladas. Essas opções não habilitam envio de laudo.

## Consulta piloto do AME em produção

No servidor 192.168.0.66, execute o comando abaixo para instalar ou atualizar o projeto Docker `iap-ame-consulta` na porta 7444. O instalador reaproveita a conexão SQL e o certificado TLS já configurados no servidor.

```bash
sudo bash deploy/piloto-ame.sh
```

A equipe entra diretamente em https://192.168.0.66:7444/integracao/ com seu usuário e senha do IAP. O piloto consulta o cadastro ativo em dbo.T_Usuarios e aplica a permissão de leitura da Central de Integrações a cada consulta. A sessão pertence à integração, expira em oito horas e se encerra pelo botão Sair. As sessões ficam em um volume temporário e a reinicialização do contêiner de consulta exige novo login.

O piloto abre o SQL em modo de leitura e valida SRV-SQL / EXAMES e as origens 1 e 2. Exibe os totais por origem e permite buscar o item do pedido ou o exame IAP. Acesso, saída e consultas autorizadas ficam no log do contêiner. Para interromper apenas o piloto:

```bash
sudo docker stop iap-ame-consulta-https-1 iap-ame-consulta-consulta-1
```
