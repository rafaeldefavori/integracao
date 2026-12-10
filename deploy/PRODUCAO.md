# Instalação independente de produção

O serviço escuta em 127.0.0.1:7142. O portal da clínica fica em /integracao/requisicoes/ e o laboratório em /integracao/. Nenhum container ou rota do IAP Web é instalado. O laboratório entra com sua conta de T_Usuarios e recebe um cookie próprio. Uma conta com troca de senha pendente deve ser regularizada pelo administrador. A clínica continua usando INTERNET. O acesso da equipe do laboratório exige uma conta ativa com `p_integracao=1` em `dbo.T_Usuarios`. As configurações, a gestão das agendas, os cancelamentos e a consulta ao log central exigem também `p_integracao_gerenciamento=1`. Para conferir ou reservar, a conta precisa ainda de uma das permissões operacionais existentes (reserva de exame, supervisão ou administração de usuários).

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

### Conferência e reserva dos dois AMEs

A atualização usa a aplicação de recebimento da homologação. A configuração prende cada conexão à instância SRV-SQL e ao catálogo EXAMES. As origens são 1 (AME SBO) e 2 (AME Limeira). O mesmo endereço e o login próprio do laboratório atendem o modo operacional. Os documentos e os serviços de outros hospitais ficam fora deste perfil.

1. No clone em /opt/iap-integracao, atualize a main e execute `sudo bash deploy/piloto-ame.sh --verificar`. A verificação lê o banco, confere a largura dos identificadores, a unicidade dos itens, os cadastros básicos e os totais por origem. O piloto continua atendendo.
2. Com backup recuperável de EXAMES e em janela de manutenção, encerre a conferência e a reserva no Delphi para as origens que serão operadas na web. Execute `sudo bash deploy/piloto-ame.sh --ativar`. O comando instala as estruturas do AME em transação, valida a consulta com as tabelas reais e inicia a aplicação e o agendador de importação. Uma falha de SQL reverte a instalação. Se o novo serviço não responder ao teste HTTPS, o instalador tenta restaurar o piloto.
3. Entre na Central, selecione a unidade de trabalho e a origem. Compare um pedido reservado pelo Delphi. Para um pedido em aberto, identifique o paciente, confirme a conferência, selecione o tipo e reserve. Confira o vínculo em t_pedidos_ame2, a unidade de reserva e a data de entrada na ficha. Valide também a etiqueta. Repita na segunda origem.
4. Os horários de importação começam desativados, com intervalo sugerido de cinco minutos. Depois de transferir a importação daquela origem do Delphi, use “Executar agora” e habilite o intervalo ou horários desejados. O envio de laudos segue no fluxo anterior.
5. Para retornar a interface à consulta, execute `sudo bash deploy/piloto-ame.sh --consulta`. O comando para o importador da web e mantém os exames, os vínculos, a configuração e o histórico gravados no SQL Server. O Delphi pode consultar e utilizar os números já reservados.

O instalador usa o acesso SQL disponível no servidor. A primeira ativação precisa de permissões para a criação das tabelas, índices e procedures e atualização das novas colunas de recebimento. Um conflito com outra versão de uma das procedures interrompe a transação e identifica o objeto para comparação. A liberação de cada operação a um usuário segue as permissões de T_Usuarios. O IAP Web, o portal da clínica e os endpoints de laudo não são publicados neste perfil.

O relatório de `--verificar` lista as unidades cadastradas e o prefixo do tipo de exame 3. O nome esperado para o paciente 0 é “Reservado”. Para o médico 0, a Central aceita “RESERVADO SBO” e “Reservado”. Cada linha com `[PENDÊNCIA]` identifica um cadastro a revisar. A ativação exige que os quatro itens passem na conferência.

Para usar um login SQL dedicado, armazene a string ODBC completa em uma linha de /etc/iap-integracao/ame.odbc (proprietário root, modo 600). O instalador dá preferência a esta credencial. O login do operador continua em T_Usuarios.
