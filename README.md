# Integrações IAP — homologação

Aplicação web de entrada de material em `/integracao/`. Na fila Salutem o operador escolhe a unidade IAP e a origem, consulta os pedidos externos, importa, identifica o paciente, confere, reserva exames em lote, registra a entrada física e a execução, imprime etiquetas e consulta o histórico.

## MV do Hospital Albert Sabin · simulador ConnectBit

A homologação inclui um serviço REST local que reproduz o manual ConnectBit 1.0 de 31/08/2026. O instalador cria um Bearer Token aleatório persistente e inicia o serviço com dois pedidos fictícios e três exames. Os dados do simulador ficam no volume Docker `sabin_dados`. A consulta, confirmação e devolução passam por HTTP entre o integrador e o simulador. A aplicação de homologação usa exclusivamente esse destino para o Sabin.

Para testar com o login do IAP Web, use uma única origem ativa em `t_config_integracoes` com **Albert Sabin** no nome e **MV** no sistema. Selecione a unidade e a origem e clique em **Importar pendentes**. Cada clique busca até 50 pedidos e informa se ainda há pedidos por importar. A recepção grava o cabeçalho e os itens em `IntegradorPedido` e `IntegradorPedidoItem`, conserva os campos originais e confirma os itens após a gravação. Repetir a importação recupera confirmações pendentes, inclusive após perda de resposta. Em **Ver pedido completo**, consulte todos os materiais e expanda o JSON original. Use **Abrir → Ver histórico** para consultar as operações de cada item.

### Roteiro de homologação

1. Selecione a unidade de trabalho e a origem **Hospital Albert Sabin**. Use **Criar lote com pacientes IAP** e depois **Importar pendentes**. O lote tem dois pedidos e três materiais. Até dois cadastros com nome, nascimento e sexo alimentam a identificação local. O código 0 fica excluído. O simulador conserva os identificadores e os nomes fictícios. Também é possível criar um **lote fictício** para exercitar o cadastro de novos pacientes.
2. Confira o paciente uma vez no cabeçalho da solicitação. Em **Configurações**, o responsável pode habilitar conferência e cadastro automáticos para novos pedidos dessa origem. Selecione o tipo de exame e os materiais para reservar um número por item. Também é possível associar um exame existente a um material sem vínculo. Pedidos anteriores à atualização entram na mesma fila.
3. Em **Controle de etiquetas**, imprima os exames **A imprimir** e confirme após verificar a impressora. Uma nova via exige motivo. O histórico registra operador, data e hora. Registre as unidades de entrada e execução no exame.
4. Em **Ver pedido completo**, cada material sincronizado permite **Testar recusa** ou **Enviar PDF de teste**. A recusa esperada por accessionNumber inválido confirma o teste de contrato. Outro erro continua visível como falha. O PDF fictício aceito não dá baixa em exame clínico.
5. Para simular a entrega de um exame liberado, use o filtro **Prontos para envio**. O gerador Delphi produz o PDF e o resultado fica no histórico local. Somente o aceite dá baixa na homologação. Os agendadores de importação e de laudos aceitam a origem Sabin. Nenhum desses testes transmite laudo ao hospital.

| Método | Caminho do gateway | Comportamento local |
| --- | --- | --- |
| GET | `/api/v1/iap/pedidos-pendentes` | Aceita dataInicial, dataFinal, modalidade, pagina e limite. A página conta pedidos e traz os exames pendentes de cada um. |
| POST | `/api/v1/iap/exames-sincronizados` | Valida pedido, atendimento, paciente, item e accessionNumber. SINCRONIZADO libera o retorno do laudo, ERRO permite nova consulta e REJEITADO encerra o item no simulador. |
| POST | `/api/v1/iap/laudos` | Aceita inclusão e alteração de PDF_BASE64 de item sincronizado. Repetir a mesma inclusão devolve o aceite anterior. |
| POST | `/_simulador/lotes` | Recurso exclusivo do simulador para acrescentar pedidos de teste. |

**Cadastro no SQL Server.** Na instância de homologação, abra o banco `EXAMES2026` e execute [configurar-sabin.sql](deploy/configurar-sabin.sql). O script reaproveita o ID da origem existente ou cria o cadastro **Hospital Albert Sabin**, sistema **MV**, ativo. O SQL Server gera o ID de uma nova origem. Para esta simulação, deixe os campos de banco, endpoints e `TOKEN_CONSUMO` sem preencher em um cadastro novo. O integrador usa o endereço interno `http://sabin-simulador:8080` e lê o token do arquivo montado pelo Docker.

**Teste direto com Postman ou Swagger.** Na rede de homologação, abra [o Swagger do Albert Sabin](http://172.17.0.26:7141/docs). Clique em **Authorize** e cole apenas o valor do token. Ele está em `/opt/iap-web/staging/segredos-simulador-sabin/token` no servidor. No Postman, use o tipo de autenticação **Bearer Token**. O Compose publica o simulador no IP `172.17.0.26` e porta `7141` por padrão. O host pode ajustar esses valores com `SABIN_SIM_IP` e `SABIN_SIM_PORT`.

AP e CITO, limite máximo de 200 pedidos por página, tratamento de repetição e regras de alteração são convenções do simulador. A exclusão do laudo retorna 422 enquanto aguarda acordo com a ConnectBit. Para a conexão oficial, ainda é preciso homologar URL, token, modalidades, prestador executor, usuário digitador, formato e versionamento de laudo.

## Tasy do Hospital Sepaco

Selecione a unidade de trabalho e a origem **Hospital Sepaco**. A fila lê as prescrições já importadas pelo Delphi em `dbo.T_Tasy_Prescricoes` e os números de exame em `dbo.T_Tasy_Exames_Vinculo`. A pesquisa aceita o início do nome, o número da prescrição, o atendimento ou o número do exame. A fila agrupa por prescrição e lista os exames e sequências que atendem aos filtros. Em **Ver pedido completo**, o operador consulta todas as sequências e os dados originais do pedido, inclusive médico e CRM.

Em `EXAMES2026.dbo.t_config_integracoes`, use um cadastro com `NOME_INTEGRACAO` contendo **Sepaco**, `NOME_SISTEMA` igual a **Tasy** e `ativo=1`. As duas tabelas legadas do Delphi são compartilhadas com a aplicação e precisam existir na homologação.

| Campo do cadastro | Valor usado na consulta |
|---|---|
| `ENDPOINT_LISTAGEM` | Endereço HTTPS do serviço SOAP usado pelo Delphi |
| `ENDPOINT_LOGIN` | Usuário do serviço (`nmUsuario`) |
| `ENDPOINT_SENHA` | Senha do serviço (`dsSenha`) |
| `BANCO_USER` | Usuário Tasy informado como `nmUsuarioBanco` |

**Executar agora** coloca uma consulta `obterListaExamesPendentes` na fila de importação. Veja o resultado em **Agendador de importação → Últimas execuções**. Cada par de prescrição e sequência é gravado uma única vez. Nas consultas seguintes, os itens existentes recebem a data da última consulta. Para ativar a rotina, abra **Programação → Hospital Sepaco → Configurar** e escolha intervalo, horários fixos ou ambos, no fuso de São Paulo.

A identificação do paciente vale para a prescrição inteira. Em **Configurações**, quem tem permissão de gerenciamento das integrações pode ativar a conferência e o cadastro automáticos para novas importações do Sepaco. Com o paciente conferido e a sequência sem exame vinculado, **Associar exame existente** permite escolher uma ficha do paciente ou um número do paciente 0 (Reservado). Para gerar números, use **Reservar exames** ou **Ajustar quantidade** e informe o total desejado para a sequência, contando os exames já vinculados. Na desassociação de vínculos antigos sem registro de criação na web, a ficha clínica é preservada.

As unidades de reserva, entrada e execução são registradas por exame. O controle de etiquetas aceita impressão em lote e exige motivo para nova via. O cancelamento de uma sequência com vários exames exige a seleção de todos os seus vínculos. O histórico reúne as operações da sequência.

Em **Prontos para envio**, o operador pode simular aceite ou recusa. O agendador de laudos também oferece PDF por exame ou concatenado por sequência para o Sepaco. A concatenação exige que todos os exames daquela sequência estejam liberados para o mesmo paciente. O Delphi gera os PDFs e o integrador arquiva a cópia usada na simulação. O envio de laudos nesta instalação é simulado localmente.

## Instalação no host do IAP Web

O IAP Web de homologação precisa estar funcionando em HTTPS, com as rotas `/api/auth/` e `/api/integracoes/salutem/` e suas operações habilitadas. O serviço usa o cookie oficial `__Host-iap-session`. O formulário envia o login diretamente ao IAP Web com o token antifalsificação. O serviço revalida a sessão em cada chamada. O frontend e o IAP Web devem compartilhar a mesma origem HTTPS.

No host de **homologação**, clone este repositório e execute na sua pasta, usando o endereço HTTPS pelo qual os operadores acessam o IAP Web.

```bash
git clone https://github.com/rafaeldefavori/integracao.git
cd integracao
sudo bash deploy/homologar.sh https://SEU-HOST:PORTA
```

Em uma instalação existente, use `git pull --ff-only` e execute novamente o script. O instalador imprime as quantidades de origens que encontrou em `EXAMES2026`. O instalador localiza a rede da API, usa a conexão SQL do ambiente, aplica as migrações e publica a rota. Ao concluir, abra `/integracao/` no mesmo endereço. O deploy exige acesso local a Docker Compose, Nginx e ao banco de homologação. A imagem inclui o ODBC Driver 18 e o gerador de Data Matrix.

| Configuração | Uso |
|---|---|
| `IAP_STAGING_DIR` | Diretório do Compose e do .env do IAP Web. Padrão `/opt/iap-web/staging`. |
| `SQLSERVER_EXAMES2026_CONNECTION_STRING` | Conexão clínica do .env existente. Fallback para `SQLSERVER_CONNECTION_STRING`. A aplicação verifica o catálogo EXAMES2026 ao abrir cada conexão. |
| `INTEGRACAO_ODBC` | String ODBC completa opcional, definida no ambiente do servidor. |
| `IAP_NETWORK`, `IAP_INTERNAL_URL` | Sobrescrevem a rede da API e seu endereço interno. |
| `IAP_NGINX_SITE`, `IAP_CA_FILE`, `INTEGRACAO_PORT` | Vhost HTTPS de homologação, CA do IAP e porta de loopback (padrão 7140). |

Em um vhost customizado, o bloco equivalente dentro do servidor HTTPS de homologação é:

```nginx
location = /integracao { return 301 /integracao/; }
location /integracao/ {
    proxy_pass http://127.0.0.1:7140/;
    proxy_set_header Host $host;
    proxy_read_timeout 180s;
}
```

O instalador exige a estrutura Salutem já usada no IAP Web (alocador, reserva, índice de importação e identificação de pacientes). As migrações locais acrescentam as cinco colunas de unidades/assinatura nas tabelas ativa e arquivada, o histórico de operações e o controle de etiquetas. Podem ser reaplicadas. O instalador usa a credencial de homologação para DDL. Também é possível aplicar os arquivos em `sql/` pelo SSMS e subir o serviço com credencial operacional. Esta precisa ler os cadastros e tabelas verificadas, executar a reserva, atualizar a ficha e o vínculo AME e gravar eventos e etiquetas. Mantenha segredos no servidor.

## MV da Unimed Piracicaba

Na unidade de trabalho, selecione **Unimed Piracicaba**. Em **Buscar no MySQL**, localize o recebimento por paciente, pedido ou atendimento e clique em **Importar pedido**. A aplicação consulta a tabela `receipts` da FastAPI com uma transação somente leitura. A fila local usa o recebimento como pedido e identifica cada item por origem, `codigoPai` e `codigo`. Uma importação repetida reconhece os itens e seus vínculos existentes no Delphi. Se a mesma chave aparecer em outro pedido, a importação é revertida e o operador recebe a chave em conflito.

Em **Pedidos importados**, a fila agrupa os materiais por solicitação. O cabeçalho reúne paciente, nascimento, atendimento e dados clínicos. Cada linha exibe a chave pai/item, o exame e as ações daquele material. A paginação conta solicitações inteiras e os filtros selecionam os materiais exibidos. A pesquisa aceita esses números, nome ou exame IAP. A data de recebimento vem da FastAPI e a data de importação registra a chegada ao IAP. Use **Identificar paciente** no cabeçalho para selecionar ou criar o cadastro. Uma única conferência vale para todos os materiais da solicitação, inclusive os ocultos pelo filtro. A reserva, a associação de exame existente, a entrada, a execução e as etiquetas continuam disponíveis por material. Retirar uma reserva mantém o paciente conferido na solicitação. Em **Ver pedido completo**, consulte o paciente, o atendimento, o convênio, a carteirinha, os dados clínicos e todos os materiais. O médico solicitante vem do pedido, quando informado. A coluna **Médico da ficha IAP** vem do exame vinculado ao material. O rodapé permite reservar os itens pendentes na mesma unidade. A seleção múltipla permite conferir, reservar, imprimir, reimprimir ou cancelar. No cancelamento, **Incluir todos os itens desses pedidos** exibe a seleção completa antes de confirmar o motivo. A desassociação exige uma reserva rastreável do integrador web e aplica os bloqueios clínicos do Salutem.

O POST da Unimed aceita os campos opcionais de texto `medicoSolicitante` e `crmSolicitante` na raiz do pedido. O CRM conserva zeros à esquerda. Para atualizar o receptor FastAPI instalado pelo pacote no servidor MySQL, execute a partir da cópia atualizada deste repositório:

```bash
sudo patch --forward -d /opt/iap-unimed -p1 < deploy/unimed-solicitante.patch && sudo systemctl restart iap-unimed
```

A atualização da aplicação web pelo instalador de homologação reaplica a visão da fila. O cabeçalho da solicitação e o pedido completo exibem os dados recebidos.

Nas novas reservas de todas as origens, o integrador procura o médico pelo CRM e depois pelo nome completo. O convênio é pesquisado pelo nome em `T_Convenios`, independentemente da origem de pagamento. Cada vínculo exige um cadastro identificado de forma única. Na falta de correspondência, a reserva prossegue com o padrão da origem para o médico e preserva o convênio definido pela rotina de reserva. No Salutem, a importação lê a coluna opcional `convenio` quando fornecida por `vw_patologia`.

**Controle de etiquetas** usa os mesmos modelos Zebra e A4, confirmação física e motivo para nova via. Em **Agendador de importação**, a Unimed aceita intervalo, horários fixos e execução imediata. Ative a programação desejada na origem. Em **Prontos para envio**, selecione **Enviar laudo à Unimed** e confirme o exame e o material. O serviço gera o PDF pelo Delphi e transmite um laudo para cada par `codigoPai` e `codigo`. O aceite confirmado registra a entrega no caderno. Em caso de resposta inconclusiva, use **Conferir entrega** antes de uma nova tentativa.

No arquivo de ambiente usado pelo Compose (na homologação, `/opt/iap-web/staging/.env`), configure `UNIMED_AUTHORIZATION` com o valor integral do cabeçalho Authorization fornecido pela Unimed. A aplicação fornece o cabeçalho X-UNIMED-VERSION. O campo `ENDPOINT_DEVOLUCAO` da origem aceita `https://cschl.unimedpiracicaba.com.br/wshosp/rest/services/receive-iap-pdf` ou pode ficar vazio para usar esse endereço. Reaplique o instalador após configurar a credencial.

No **Agendador de laudos**, selecione a origem e marque **Enviar laudos reais à Unimed neste horário**. Os horários antigos começam com essa opção desmarcada. Aceites simulados anteriores ficam no histórico e os itens elegíveis entram na fila de envio real. Uma confirmação real ou uma entrega legada confirmada impede um novo envio.

A configuração usa a linha ativa de `t_config_integracoes` com nome **Unimed Piracicaba** e sistema **MV**. O usuário MySQL precisa de leitura de `receipts` a partir dos contêineres web e importador. A reserva usa `ORIGEM` (código de pagamento), `PROCEDENCIA` e `NO_MEDICO_PADRAO` (0 quando vazio).

### Diagnóstico da consulta MySQL

Na pasta do repositório no host de homologação, execute `git pull --ff-only` e `sudo bash deploy/testar-mysql-unimed.sh`. O teste usa a rede e as credenciais da aplicação web em execução, inclusive na versão inicial da recepção Unimed. Ele valida o login e a consulta às colunas de `receipts` com `LIMIT 0`. A saída informa a etapa e o código do MySQL. Quando o servidor informa um IP de cliente numa recusa de login ou de host, o diagnóstico também mostra esse IP para conferir a conta autorizada.

## Fluxo Salutem

1. Selecione a unidade que está trabalhando e a origem. A lista lê `t_config_integracoes` e inclui as origens identificadas nos pedidos AME de `t_pedidos_ame2`. Cadastros antigos podem usar somente o nome da clínica. Origens sem cadastro de conexão, inativas ou com sistema a identificar permitem consultar o histórico. O seletor sinaliza os outros sistemas. A unidade de trabalho independe da origem.
2. Em **Buscar no Salutem**, marque os pedidos novos e importe. O IAP Web já lê a view do PostgreSQL e deduplica o recebimento em `t_pedidos_ame2`. A lista local lê a mesma tabela do Delphi. Use o filtro por situação, período, nome, item ou número de exame.
3. Na listagem, confira nome, nascimento, dados clínicos, procedimento e médico. Use **Identificar paciente** na linha para selecionar um cadastro ou criar um novo. Com o paciente identificado, clique em **Confirmar conferência** na linha ou marque os pedidos revisados e use **Conferir selecionados**. Cada confirmação é gravada no IAP Web. Se uma falhar, a tela informa quantas foram gravadas e qual pedido precisa de revisão. O cadastro de um novo paciente é explícito.
4. Selecione pedidos conferidos, o tipo anatomopatológico e **Reservar selecionados**. A procedure Salutem atual aloca o prefixo B. O integrador mostra apenas tipos dessa família. A aplicação grava a unidade de reserva e o tipo para cada novo número dentro da transação da reserva. Repetir um lote preserva as unidades já registradas.
5. Ao receber o material, use **Registrar entrada**. Na execução, use **Registrar execução**. Cada registro identifica o exame, o operador, a unidade e a data. Na reserva, a ficha recebe a data de importação do pedido. O registro de entrada identifica a unidade que recebeu o material. As unidades usam os campos já existentes em produção. Na homologação do arquivamento, confira que a rotina externa de cópia para T_Arq_Exames transporta os cinco campos.
6. Para imprimir, selecione exames reservados e clique em **Etiquetas**. Gere o PDF no modelo A4 0718, A4 0925 ou rolo Zebra TLP2844 (três colunas). Ajuste margens, intervalos e posição inicial, imprima no driver a 100% e confirme o lote após verificar a saída física. Na Zebra, o padrão gira o conteúdo de cada etiqueta 90° à esquerda. O configurador também permite 90° à direita ou sem giro e guarda a escolha neste navegador. Configure o papel do driver com a largura do rolo e a altura de uma fileira indicadas na tela (103 × 19 mm nas medidas padrão), com rotação automática desativada. A geração do PDF e a confirmação são registradas separadamente.
7. **Desassociar exame** solicita o motivo e confirmação do exame e do pedido. A aplicação grava paciente 0 e médico 0 após conferir os dois cadastros Reservado, limpa os dados clínicos e de identificação copiados para a ficha, retira o vínculo e a conferência, cancela as etiquetas pendentes e reabre o pedido. O ID do exame permanece ocupado. Data do exame, tipo e origem de pagamento obrigatórios e unidade histórica de reserva são preservados. O pedido original, o cadastro de pacientes e médicos e os eventos anteriores permanecem consultáveis. Uma nova reserva usa o alocador habitual.

### Configurações

Em **Configurações → Etiquetas**, escolha Data Matrix ou QR Code, a fonte do número em pontos e o lado do símbolo em milímetros. A configuração vale para o laboratório inteiro, inclusive nas reimpressões. Campos em branco usam as medidas do modelo. O PDF limita o tamanho à área útil da etiqueta escolhida. Margens, posição inicial e rotação continuam no diálogo de impressão.

Em **Pacientes por integração**, salve as opções de cada origem. Ambas começam desligadas. A importação manual, os horários e os ciclos aplicam a escolha aos novos pedidos. A conferência exige uma correspondência única por nome completo e nascimento, com CPF e sexo compatíveis quando informados. O cadastro automático usa os dados da origem, vincula o paciente e mostra **Novo** na fila. Com apenas o cadastro habilitado, a conferência continua a cargo do operador. Possíveis duplicatas, divergências ou dados obrigatórios ausentes ficam para revisão. O histórico registra a decisão e o responsável. Na Unimed, todos os materiais do recebimento compartilham o cadastro.

### Associar exame existente

No Salutem, **Abrir** mostra o pedido com os dados do paciente, médico, CRM, especialidade, procedência e material biológico.

Após conferir o paciente, use **Associar exame existente** no material do Salutem ou da Unimed. A lista inclui os exames do paciente disponíveis em `T_Exames`, inclusive os que já têm data de saída. Nesses casos, a data aparece na pesquisa e na confirmação. A associação preserva a ficha e o laudo. Nos exames do próprio paciente, a busca aceita a parte numérica sem a letra inicial. Uma busca pelo número completo informa se o exame está arquivado ou já tem vínculo. Para localizar uma ficha do paciente **0 (Reservado)**, informe o código completo com a letra. Selecione o exame, confira paciente e material e confirme. O histórico registra exame, operador, horário e unidade. Na Unimed, cada chave pai/item recebe seu próprio número.

O exame do próprio paciente mantém o médico registrado na ficha. Se uma ficha reservada estiver com médico 0 e a integração não localizar um médico cadastrado, a associação mantém o código 0. Para um número reservado, o integrador preenche a identificação e a ficha anatomopatológica, com os dados clínicos da origem. Ao desassociar, o integrador verifica se houve trabalho clínico e recupera os dados anteriores à associação. A opção segue a permissão de reserva do operador e as integrações operacionais na homologação.

Em **Controle de etiquetas**, selecione a origem e use **Situação → A imprimir** ou **Impressas**. Cada reserva atual aparece uma vez. Após gerar o PDF, a etiqueta fica **A confirmar**. Verifique a saída física e confirme o lote. Se fechou a janela, o usuário que gerou o PDF pode usar **Confirmar etiqueta** por exame na fila. Em **Impressas**, a ordem inicial é a da última confirmação, com data e hora de São Paulo e responsável. É possível selecionar várias etiquetas para imprimir ou reimprimir nos modelos já configurados. Ao gerar uma nova via, informe o motivo. Em um lote, ele vale para todos os exames reemitidos. O histórico do pedido registra a solicitação com o motivo e o usuário. Ao confirmar a saída física, o integrador também grava no histórico de cada exame (`T_log_caderno`) o motivo, o operador e o horário de São Paulo. Em uma confirmação parcial, entram no caderno apenas as reimpressões confirmadas. **Abrir → Ver histórico** mostra cada emissão e confirmação registrada pelo integrador.

Em **Pedidos importados**, **Listar por → Data da importação** ordena a fila por chegada ao IAP. Os filtros **De** e **Até** usam a mesma data selecionada. Para consultar a data atribuída pelo Salutem ao atendimento, escolha **Data do pedido no Salutem**. As duas datas aparecem na lista, em **Abrir** e nos itens importados do agendador. Os novos recebimentos usam o horário de São Paulo. No acervo anterior, uma importação agendada identificada pelo histórico pode ser convertida de UTC. Nos demais casos a tela identifica o horário original como **fuso não registrado**. Registros sem data de importação aparecem como **Não registrada**.

Para cancelar um pedido na homologação, use **Cancelar pedido** na linha ou marque vários da mesma origem e clique em **Cancelar selecionados**. A confirmação exige um motivo comum. Pedidos com reserva passam pelas verificações da desassociação. Se um item estiver bloqueado ou o vínculo tiver mudado, todo o lote é revertido. **Situação → Cancelados** permite abrir o motivo, o responsável e a data. O registro local impede outra importação do mesmo item.

O acesso à Central exige `T_Usuarios.p_integracao=1`. A desassociação e o cancelamento exigem também `p_integracao_gerenciamento=1`. Bloqueios incluem exame compartilhado, arquivado, com envio, execução, assinatura, conteúdo de laudo, bloco, procedimento ou documento. Para uma reserva antiga do Delphi sem evento de reserva web, a aplicação compara paciente, data, tipo, ficha de anatomia e observação do pedido com o padrão legado. Falha em qualquer verificação reverte toda a operação. Nenhum cancelamento externo é transmitido ao Salutem.

## Simulação de entrega de laudos ao AME

O integrador usa o **IAPBackend Delphi** configurado em `MedicalPdf__BaseUrl` no `.env` do IAP Web de homologação. Ele autentica o operador em `/api/v1/auth/login` e chama `/api/v1/laudos/gerar-pdf` com o token temporário desse usuário, o número do exame e o timbrado. A aplicação valida o número do exame retornado, o tipo do arquivo e os bytes do PDF.

Em **Pedidos importados**, escolha a origem e selecione **Situação → Prontos para envio**. A lista inclui as recusas que já podem ser tentadas novamente. Após o aceite, o pedido passa para **Enviados**.

Em um exame reservado e liberado, **Simular envio** mostra o pedido, o paciente, o exame e o prontuário. A aplicação verifica saída, visibilidade, auditoria e vínculo do paciente. Ela prepara o JSON do Salutem com `itemPedidoExameId`, `pacienteId` (prontuário), `crm` vazio e `arquivo` em Base64. O retorno é produzido pelo próprio integrador. O endereço e as credenciais de devolução do AME não são consultados.

Para testar os dois resultados no mesmo pedido, siga esta ordem.

1. **Simular recusa (HTTP 422)** registra a tentativa no histórico e mantém o pedido na fila **Falhas de envio / a confirmar**, disponível para **Repetir simulação**.
2. **Simular aceite (HTTP 200)** grava a entrega no pedido, atualiza o caderno do exame e retira o item da fila de pendências. Em **Enviados**, o pedido aparece como **Entrega simulada**. **Ver laudo da simulação** abre o PDF usado nessa tentativa.

O histórico identifica o operador, a data, o resultado e as simulações. Uma falha de geração no Delphi também fica disponível para nova tentativa. Entregas anteriores continuam consultáveis com **Ver laudo enviado**. Quem tem permissão de gerenciamento das integrações pode concluir a baixa de uma entrega antiga pendente de confirmação pela opção **Conferir entrega**.

## Agendador de importação do Salutem

O deploy inicia o serviço Compose `importador`. Na instalação, o integrador identifica pelo nome as origens Salutem habilitadas de AME Limeira e SBO (incluindo AME Santa Bárbara d’Oeste) e inicia a primeira busca após cinco minutos. A configuração fica vinculada ao ID da integração. Reinstalar preserva intervalos, horários e pausas. Se o cadastro usa outro nome, selecione a origem em **Agendador de importação → Configurar**.

Por origem, informe o **intervalo em minutos**, os **horários fixos diários** de São Paulo, ou ambos. Quando os dois vencem juntos, o serviço faz uma busca. **Executar agora** também funciona com a programação pausada. Se a origem já tem uma busca pendente ou em andamento, o botão indica a execução existente. A aba **Últimas execuções** registra o acionamento, o usuário ou sistema, os novos, os já existentes e os erros. **Ver itens** lista os pedidos novos e os rejeitados.

O worker usa a configuração PostgreSQL de `t_config_integracoes`, consulta `public.vw_patologia` em transação de leitura e grava em `EXAMES2026.dbo.t_pedidos_ame2`. Cada consulta percorre os itens pendentes, inclusive os antigos, e ignora os status LAUDADO, CANCELADO e EXCLUIDO. Cada lote usa a mesma trava `SALUTEM_IMPORT_<origem>` do IAP Web e revalida a chave antes de inserir. Os novos pedidos ficam em **Pedidos importados → Não reservados** para identificação e conferência. A falha de uma origem fica no histórico. Uma reinicialização retoma a execução a partir do último lote confirmado.

A opção de operações do IAP Web (`Integracoes__PermitirOperacoesSalutem=true` no ambiente de homologação) também governa o worker. A gestão da agenda usa a permissão de gerenciamento e a execução avulsa também está disponível para operadores. Use **Atualizar** para acompanhar a busca após fechar e reabrir a tela.

## Agendador de laudos

Em **Agendador de laudos → Novo horário**, informe a hora de São Paulo, marque as integrações Salutem e escolha o retorno simulado. Um horário pode incluir AME Limeira e SBO juntos ou cada origem pode ter vários horários. Para testar no mesmo pedido, configure primeiro uma recusa e depois um aceite. O AME usa um PDF por pedido. Cada tentativa aparece no histórico do pedido e o resumo por origem fica em **Últimas execuções → Ver pedidos**.

O serviço `agendador` inicia com o deploy, roda sem navegador aberto e aguarda o cadastro de horários. A configuração exige acesso à Central e permissão de gerenciamento das integrações. O agendador revalida o usuário que salvou o horário e usa a conta dele no Delphi. Para pausar as próximas execuções, edite o horário e desmarque **Horário ativo**. Alterações valem para as próximas ocorrências. Execuções já enfileiradas mantêm a configuração registrada.

Cada execução seleciona os **Prontos para envio** da origem e verifica novamente o vínculo e a liberação antes da baixa. Uma falha ou recusa fica disponível no próximo horário daquela origem e na fila manual. A baixa e o resultado do item são gravados juntos. Ao reiniciar, o serviço retoma os itens pendentes e recupera a ocorrência vencida mais recente de cada horário ativo. Para acompanhar o processo no servidor, consulte os logs do serviço Compose `agendador` do projeto `iap-integracao-homologacao`.

## Validação

`python -m unittest discover -s tests -v` verifica as regras de acesso e entradas. Os testes SQL utilizam exclusivamente uma instância descartável local do SQL Server 2022 com compatibilidade 100. O arquivo de CI cria essa instância, usa pacientes sintéticos e um substituto da procedure legada para testar a transação, as unidades, a desassociação, o bloqueio por vínculo compartilhado e a emissão de etiquetas. A validação do fluxo completo com a procedure instalada, PostgreSQL, sessão do IAP Web e impressão física é feita na homologação do laboratório.

A homologação contempla AME Salutem e MV Unimed Piracicaba com recebimento manual ou agendado e devolução por origem.

## Requisição manual das clínicas

O portal da clínica fica em `/integracao/requisicoes/`. O laboratório continua entrando em `/integracao/` pelo IAP Web. A migração cria a origem **Requisição online** com sistema **MANUAL WEB** quando o cadastro usa a chave de identidade padrão. Em um cadastro com numeração própria, use uma única origem ativa com esse sistema.

O portal autentica no banco **INTERNET** da mesma instância SQL. A conta precisa estar ativa, ser do tipo **ATENDIMENTO** e ter `libera_requisicao_online=1`. Libere `libera_anato` e/ou `libera_cito` e associe ao menos uma origem de pagamento e uma procedência. A conta de serviço do integrador precisa de SELECT nas tabelas `INTERNET.dbo.t_usuarios_internet`, `t_usuarios_internet_perm` e `t_usuarios_internet_perm_procedencia`. Nenhuma senha desse cadastro é alterada. A sessão do portal é separada da sessão do operador.

1. A clínica seleciona tipo, origem de pagamento e procedência, preenche o formulário e salva. Cada formulário representa uma requisição e recebe um número. Os campos do verso da citologia ficam reservados ao processo técnico do laboratório.
2. A clínica anexa os documentos com tipo e descrição (por exemplo, **Laudo imagem** e **Endoscopia**). PDF, JPEG, PNG, GIF, WebP e vídeos MP4, MOV e WebM são aceitos, até 100 MiB por arquivo e 100 arquivos por requisição. A reprodução de vídeo depende do codec do navegador. Cada conta vê suas próprias requisições dentro das permissões vigentes.
3. O laboratório seleciona a unidade e **Requisição online → Receber requisições**. Pode visualizar antes de receber. Na fila de pedidos importados, identifica e confere o paciente e reserva um exame do tipo compatível. Alterações feitas pela clínica entre o recebimento e a reserva exigem nova conferência. Depois da reserva, a ficha permanece bloqueada para edição, inclusive se o exame for desassociado. Continua sendo possível anexar documentos.
4. O serviço `documentos` lê a fila a cada 20 segundos. Copia apenas anexos de pedidos conferidos e com exame vinculado. Usa `t_config_geral.path_documentos\AA\LETRA\EXAME\`, com ano e letra extraídos do número do exame. Gera um nome de arquivo único, verifica o conteúdo por SHA-256 e só então grava em `t_documentos` o exame, caminho UNC, data/hora da inclusão original no horário de São Paulo, tipo, login responsável e descrição. A aplicação também registra quando a cópia foi concluída. O temporário fica no volume privado `req_temporarios` e só é removido após confirmação no SQL. Preserve esse volume nos backups enquanto houver documentos pendentes.
5. Novos anexos seguem a mesma fila. Em caso de indisponibilidade do compartilhamento, o documento permanece pendente, com nova tentativa após cinco minutos. Em **Ver pedido completo → Importar novos documentos** o operador pode antecipar a próxima tentativa. As duas interfaces possuem visualizador.

O integrador e o serviço de documentos precisam alcançar o compartilhamento por SMB (TCP 445). As credenciais são lidas de `EXAMES2026.dbo.t_config_geral`. Quando as colunas de autenticação têm nomes diferentes dos reconhecidos, configure **os nomes das colunas** em `REQ_COL_USER` e `REQ_COL_PASS` no .env de homologação e execute novamente o instalador. Não coloque as senhas nessas variáveis. A aplicação não utiliza um diretório alternativo se o caminho oficial estiver indisponível.

Para verificar a instalação local sem exibir credenciais, execute:

```bash
docker exec "$(docker ps -q --filter label=com.docker.compose.project=iap-integracao-homologacao --filter label=com.docker.compose.service=documentos)" python -m integracao.verificar_requisicoes
```

A opção `--testar-escrita` acrescenta um teste de criação e remoção de um arquivo temporário no compartilhamento oficial.

### Identificação da requisição e dos frascos

A fila e o portal usam **R** para o número IAP da requisição e **F** para o número permanente do frasco. As duas sequências são compartilhadas entre as origens e podem ter lacunas. Pedido, item e número de exame do sistema de origem continuam preservados. No menu **Rastrear R/F**, procure o código mesmo sem saber qual origem selecionar.

Na ficha online de anatomopatológico, adicione uma descrição por frasco. Após salvar, cada linha mostra o seu identificador. Um frasco removido não tem seu identificador reutilizado. A conferência do paciente vale para a requisição inteira. Na reserva, selecione os frascos desejados. O sistema cria um exame individual para cada um e mantém a ficha bloqueada desde a primeira reserva.

Os anexos da requisição são comuns aos materiais. O serviço grava um registro em **t_documentos** por anexo e exame confirmado, inclusive para reservas feitas em momentos diferentes. A migração 023 preenche os identificadores dos pedidos já importados e pode ser reaplicada.

Para implantar o portal independente, consulte [Instalação de produção](deploy/PRODUCAO.md).

Na área da clínica, **Meus dados** permite atualizar nome, e-mail, CRM e telefone da própria conta. Nome e senha são do cadastro do Laudo Online. Se os campos de contato ou CRM não existirem como colunas de texto reconhecidas em INTERNET, os respectivos valores ficam em IntegradorPerfilClinica (migração 025). A troca exige a senha atual, encerra as sessões do portal de requisições dessa conta e registra a operação sem valores de perfil ou senhas. A conta SQL precisa de UPDATE nos campos correspondentes de INTERNET.dbo.t_usuarios_internet.
