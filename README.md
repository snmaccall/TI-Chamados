# Centro — portal de chamados

O navegador acessa o servidor Python em `http://127.0.0.1:8765` por padrão. Apenas o servidor se conecta ao PostgreSQL. O banco guarda usuários, cargos, hashes de senha (PBKDF2-HMAC-SHA256), logs, chamados, chat, imagens e avisos. O navegador guarda a preferência de tema e o cache dos arquivos públicos. As sessões expiram após 30 minutos de inatividade e ao reiniciar o processo.

## Como iniciar

| Objetivo | Onde começar |
| --- | --- |
| Usar o portal com dados reais | [Configurar o servidor no Windows](#configurar-no-windows) e executar `python servidor.py` |
| Atualizar o servidor | [Seguir o procedimento de atualização](#atualizar-uma-instalação-existente) |
| Proteger e recuperar os dados | [Consultar o guia de backup](docs/backup.md) |

Extraia o ZIP em uma pasta própria antes de iniciar. O pacote contém o código e a documentação. O banco, as credenciais e os backups ficam separados. Para os colaboradores, distribua o endereço do portal na rede interna.

## Atualizar uma instalação existente

1. Faça uma cópia do banco e valide a restauração em um ambiente separado. Consulte o [guia de backup](docs/backup.md).
2. Pare a versão anterior do servidor antes de iniciar a nova. Se a instalação usa um proxy fora do Render, confira `HOST` e `TRUST_PROXY`. Definir apenas `PORT` mantém a escuta local.
3. Execute `python -m pip install -r requirements.txt` no ambiente do servidor. Com `DATABASE_URL` configurada, inicie `python servidor.py`. O servidor aplica `migrations/schema.sql` automaticamente. Em bases grandes, reserve uma janela para criar os índices. Não execute a importação do legado novamente.
4. Confira `/readyz`, recarregue as abas já abertas e entre novamente. Clientes antigos sem a versão do chamado precisam atualizar a página para alterar o status ou cancelar.

### Histórico de versões e retorno

Guarde a cópia do código (ou o resultado de `git rev-parse HEAD`) junto da cópia do banco feita antes de cada atualização. Use `git log --oneline` para consultar as versões anteriores.

Se precisar voltar para uma versão anterior, suspenda as gravações e preserve também uma cópia do banco atual. Valide a versão escolhida junto da cópia de banco correspondente em ambiente isolado antes de qualquer troca. Voltar o código pelo Git não recupera o banco.

## Estrutura do projeto

| Arquivo ou pasta | Finalidade |
| --- | --- |
| `servidor.py` | Iniciar o portal e administrar credenciais pelo terminal |
| `requirements.txt` | Instalar as dependências do Python |
| `backend/` | Configuração, autenticação, banco, rotas e regras do sistema |
| `web/` | Interface, estilos, scripts e ícones |
| `migrations/schema.sql` | Criar e atualizar a estrutura PostgreSQL |
| `migrar.py` e `migrations/importar_legado.py` | Importar dados da versão anterior uma única vez |
| `scripts/backup.py` e `docs/backup.md` | Criar, verificar e restaurar cópias de segurança |

Execute os comandos na raiz do projeto. Os módulos JavaScript são carregados diretamente pelo navegador. Para abrir o portal, use o endereço HTTP do servidor. Ao adicionar um recurso público, confira a lista `FILES` em `backend/config.py` e o cache em `web/sw.js`.

## Configurar no Windows

1. Prepare o Python 3.12 e um banco PostgreSQL com TLS. A conta do servidor precisa de permissão para criar e atualizar o esquema. Se usar Supabase, utilize a conexão de sessão. Para importar dados antigos, comece com um banco vazio.
2. Abra o PowerShell na pasta do projeto e configure a conexão nesta janela (entrada oculta):

   ```powershell
   python -m pip install -r requirements.txt
   $segredo = Read-Host "Informe a URL de conexão do PostgreSQL" -AsSecureString
   $env:DATABASE_URL = [System.Net.NetworkCredential]::new('', $segredo).Password
   ```

3. **Escolha uma opção antes do primeiro uso:**
   - **Preservar o sistema anterior:** siga a seção de importação abaixo antes de criar usuários.
   - **Começar do zero:** execute `python servidor.py criar-usuario`, informe `admin` e escolha uma senha com pelo menos 8 caracteres. O primeiro administrador continua sendo criado no terminal. Os demais usuários podem criar contas de colaborador pela tela de login.
4. Execute `python servidor.py` e acesse `http://127.0.0.1:8765`. As tabelas, índices e políticas de Row Level Security (RLS) são aplicados automaticamente na inicialização. Em outro terminal, configure `DATABASE_URL` novamente antes de usar `criar-usuario` ou `redefinir-senha`.

## Variáveis de ambiente

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `DATABASE_URL` | *(obrigatória)* | URL de conexão ao PostgreSQL com TLS obrigatório. |
| `HOST` | `127.0.0.1` (`0.0.0.0` se houver `RENDER_EXTERNAL_URL`) | Endereço de escuta do servidor HTTP. |
| `PORT` | `8765` | Porta HTTP. |
| `RENDER_EXTERNAL_URL` | — | Origem externa permitida em deploy no Render. |
| `ALLOWED_ORIGINS` | — | Lista opcional de origens extras permitidas, separadas por vírgula. |
| `TRUST_PROXY` | Desativado, exceto com `RENDER_EXTERNAL_URL` | Ative somente atrás de um proxy que substitua os cabeçalhos `X-Forwarded-Proto` e `X-Forwarded-For` e restrinja o acesso direto ao processo Python. |
| `HTTP_MAX_CONNECTIONS` | `64` | Conexões HTTP atendidas simultaneamente por processo. O servidor responde 503 e indica nova tentativa após 2 segundos ao atingir o limite. |
| `DB_POOL_MAX_SIZE` | `8` | Total máximo de conexões do pool por processo, incluindo ociosas, em uso e em abertura. |
| `DB_POOL_TIMEOUT` | `5` | Segundos de espera por uma vaga no pool. Use 0 para retornar 503 imediatamente quando cheio. O estabelecimento da conexão tem limite separado de 10 segundos. |
| `DB_POOL_MAX_IDLE` | `120` | Tempo máximo (segundos) de uma conexão ociosa no pool. |

## Cadastro e setor

Em **Criar conta**, informe usuário, setor, senha e confirmação. O cadastro abre uma sessão de colaborador imediatamente. O menu lateral e a tela inicial exibem **Histórico de chamados** após o primeiro chamado criado pela conta. O acesso permanece mesmo que ele seja concluído ou cancelado. Qualquer pessoa que alcance o portal pode se cadastrar. Restrinja o acesso à rede da empresa. A API aceita até cinco tentativas em 15 minutos por IP. Os nomes `admin` e `terminal` ficam reservados no cadastro da tela de login.

A TI também pode criar usuários em **Administração → Usuários e cargos**. O setor é obrigatório nos dois formulários, aceita até 100 caracteres e aparece na lista de usuários. Ao abrir um chamado, o portal preenche **Seu nome** com o nome de usuário da conta e **Setor** com o setor cadastrado. Ambos podem ser editados para aquela solicitação. Contas antigas e criadas no terminal continuam funcionando mesmo sem um setor salvo.

## Desempenho e capacidade

- O servidor filtra a busca por título, solicitante, técnico ou protocolo e retorna 10, 25 ou 50 chamados por página, dos mais recentes para os mais antigos. O painel conta todos os registros visíveis ao usuário. A busca aguarda 300 ms após a digitação.
- Ao abrir um chamado, o navegador recebe a descrição e até 50 mensagens recentes. **Ver mensagens anteriores** busca até 50 por vez, com os anexos da página. A atualização automática usa o identificador da última mensagem recebida para buscar as novas em lotes de até 50. Os avisos continuam independentes dos filtros e da página.
- A cada consulta periódica, um único `SELECT` verifica a validade da sessão e as revisões do painel. Sem mudanças, o servidor dispensa as consultas de contagem, listagem e avisos. Com uma conversa aberta, essa verificação também procura mensagens posteriores ao cursor.
- O servidor atualiza os contadores de `painel_revisoes` na transação que altera os chamados ou confirma a leitura dos avisos. Se houver manutenção direta via SQL, recarregue a página para obter um retrato completo.
- Ajuste os limites de conexões com base na carga observada. Some os limites dos processos que compartilham o banco e reserve conexões para manutenção e backup. Reinicie o servidor depois de alterar as variáveis.

## Importar o SQLite e o navegador antigos

Interrompa alterações na versão antiga durante a transferência. Faça uma cópia de `legado\centro.db`. Abra o Centro **no perfil e endereço de navegador em que os chamados foram gravados**. No Console do DevTools do Chrome, execute:

```javascript
copy(JSON.stringify({
  tickets: JSON.parse(localStorage.getItem('centralti-tickets-v1') || '[]'),
  notifications: JSON.parse(localStorage.getItem('centralti-notifications-v1') || '[]')
}))
```

Salve o conteúdo copiado como `exportacao.json` em UTF-8, fora de pastas públicas. Se nunca houve dados no navegador, use `{"tickets":[],"notifications":[]}`.

```powershell
python migrar.py legado\centro.db "C:\caminho\exportacao.json"
```

A importação preserva protocolos, datas, conversas, cargos e credenciais. Chamados sem conta identificável ficam visíveis apenas para administradores. O script não modifica o SQLite nem o navegador, grava em uma transação e reconhece uma cópia já importada.

## Acesso, segurança e atualizações

- **Controle de acesso:** chamados e chat ficam restritos ao titular e aos administradores. Apenas administradores alteram status, consultam logs e gerenciam usuários/cargos. O criador pode cancelar enquanto o chamado estiver aberto. A TI pode cancelar tanto na fila quanto em atendimento.
- **Senhas e sessões:** novas contas e redefinições exigem no mínimo 8 caracteres (contas legadas continuam conseguindo entrar normalmente). Cookies de sessão usam `HttpOnly`, `SameSite=Strict` e `Secure` sob HTTPS.
- **Revogação de acesso** — A redefinição de senha pelo terminal e a mudança efetiva de cargo incrementam `usuarios.auth_version`. Cada operação autenticada confere essa versão no banco. Uma sessão antiga exige novo login na próxima consulta, mesmo que a senha tenha sido alterada em outro processo. As sessões em si continuam locais ao processo.
- **Edição simultânea** — As requisições de status, atribuição e cancelamento enviam `version`. Se a versão recebida divergir da atual, a API retorna HTTP 409 sem gravar. Use **Revisar status** para conferir o estado atual antes de escolher novamente. O campo `previous` continua obrigatório para alterações de status.
- **Rede da empresa** — Use um endereço interno com HTTPS e um proxy reverso configurado pela TI. O processo Python continua usando HTTP. O portal limita requisições por IP, valida origem e tipo de conteúdo e mantém o controle de acesso no servidor. O banco tem RLS habilitado.
- **Monitoramento** — Por `GET` ou `HEAD`, `/healthz` informa se o processo está respondendo. `/readyz` faz uma consulta simples ao banco, responde 200 em caso de sucesso e 503 em caso de indisponibilidade.

## Imagens e prints

Em **Novo chamado** ou na conversa, use **Anexar imagens**, arraste os arquivos para a janela ou cole um print com **Ctrl+V**. Confira as miniaturas e use **×** para remover uma seleção antes de enviar. A descrição continua obrigatória na abertura. No chat, a imagem pode ir sozinha. Clique em uma miniatura enviada para ampliar ou baixar a imagem armazenada.

- Cada envio aceita até 3 imagens estáticas PNG, JPG/JPEG ou WebP de até 5 MB (5.242.880 bytes) e 25 megapixels por arquivo. O servidor verifica o conteúdo, a extensão e as dimensões. Se uma imagem falhar, todo o envio é recusado.
- Somente o titular e os administradores podem acessar as imagens. O histórico administrativo mostra as quantidades. O servidor recodifica a imagem, remove metadados e limita a maior dimensão a 2.560 pixels. A tabela `anexos` guarda a versão processada e a miniatura. O cancelamento preserva as imagens e as mesmas permissões de leitura.
- Confira se o print expõe dados pessoais ou senhas. Fotos originais podem conter metadados de localização. Recorte ou remova informações sensíveis antes de enviar.
- Se houver proxy reverso, permita requisições de pelo menos 16 MiB nas rotas de criação de chamados e de mensagens. O servidor processa até dois envios de imagens por vez por processo. Monitore o espaço no banco e nos backups.

## Histórico de eventos

Em **Administração → Histórico de eventos**, procure um chamado ativo, concluído ou cancelado por protocolo, título, solicitante ou técnico. Escolha o chamado para abrir a linha do tempo. **Voltar à lista** mantém a busca e a página selecionadas. O acesso ao histórico de eventos é exclusivo dos administradores. Os 20 eventos mais recentes aparecem primeiro. Use **Ver eventos anteriores** para carregar mais 20.

- A abertura mostra a conta que criou o chamado. O nome informado no formulário pode ser diferente. Cada mensagem mostra autor e horário, com o texto disponível na conversa.
- A linha do tempo registra atribuição, transferência, aceite, devolução à fila, conclusão, reabertura e cancelamento. Cada mudança informa o autor, a data e a hora local do navegador, o status anterior e o novo. Se outro técnico ficou responsável pelo atendimento, o histórico também mostra o nome dele.
- Os dados de abertura e chat vêm de `chamados` e `mensagens`. O servidor grava as mudanças de status em `eventos_chamado` na mesma transação do atendimento. A chave por chamado e versão impede a duplicação. O servidor intercala os registros pela data, pelo tipo e pelo identificador. Cada consulta retorna até 20 eventos, sem o texto das mensagens. As páginas anteriores não recarregam a lista nem os avisos.
- O sistema indica **Histórico parcial** quando identifica alterações anteriores sem registro. As datas de aceite e conclusão de chamados antigos só aparecem se tiverem sido registradas.
- **Cancelar chamado** solicita confirmação e aceita um motivo opcional de até 300 caracteres. O solicitante e a TI podem consultar o motivo, o autor e a data no detalhe. A aba ADM mantém o evento. Os avisos pendentes desse protocolo saem da fila.
- O cancelamento é definitivo. A conversa, os anexos e o responsável ficam disponíveis para consulta no histórico. O status `Cancelado` tem filtro próprio e fica fora das contagens de ativos e de resoluções. Não há expurgo automático. A empresa deve definir o prazo de guarda dos registros e das cópias.

## Notificações

- **Som de novo chamado:** com o portal aberto, os administradores ouvem um toque baixo de duas notas por atualização com novos avisos de abertura não lidos. A primeira consulta após entrar ou recarregar a página é silenciosa. Se o navegador bloquear o áudio, clique no portal para liberá-lo. A consulta ocorre a cada 15 segundos e pode demorar mais em abas em segundo plano.
- **Abertura:** o titular recebe confirmação de envio. Cada administrador existente, exceto o próprio titular, recebe um aviso no sino.
- **Aceite:** quando o status passa de `Aberto` para `Em andamento`, o sistema registra qual administrador aceitou o chamado (exibido na lista, no modal de detalhes, nas notificações e pesquisável na busca) e envia um aviso ao titular identificado, salvo se ele próprio aceitou o chamado. Reabrir o chamado para `Aberto` limpa o responsável e remove o aviso de aceite.
- **Leitura** — Ao abrir o sino, o navegador confirma apenas os avisos exibidos, em lotes de até 100 itens. Cada item informa `id`, `type` e `version`. Avisos novos ou de outra revisão ficam pendentes. Abas da mesma conta usam `BroadcastChannel`, quando disponível, para reduzir toques duplicados.
- **Conclusão:** a mudança de status e a remoção dos avisos acontecem na mesma transação. Mensagens no chat não geram avisos.

A lista também é sincronizada ao entrar, ao recuperar o foco e quando a conexão retorna. As consultas não se sobrepõem. Se houver uma gravação durante uma consulta, o painel consulta o servidor de novo ao terminar. Em caso de falha, a lista anterior fica visível com um aviso e o botão **Atualizar agora**.

## Conferir a instalação

Com o servidor em execução, verifique [a resposta do processo](http://127.0.0.1:8765/healthz) e [a conexão com o banco](http://127.0.0.1:8765/readyz). Ajuste os endereços se tiver alterado a porta. Ambos devem responder com HTTP 200. Confira o login e o acesso da TI antes de liberar o portal na rede.
