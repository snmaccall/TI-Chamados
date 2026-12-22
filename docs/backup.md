# Backup e ensaio de restauração do Centro

O utilitário copia as tabelas `public.usuarios`, `logs`, `chamados`, `eventos_chamado`, `mensagens`, `anexos`, `avisos` e `importacoes`, com suas estruturas e sequências de IDs. As imagens processadas e as miniaturas ficam em `anexos`. Considere o volume das imagens ao dimensionar o armazenamento e o tempo de restauração. Papéis do servidor, concessões de acesso, arquivos do projeto, objetos externos e outros serviços do Supabase ficam fora da cópia. A tabela `painel_revisoes` guarda somente contadores de sincronização. O servidor a recria na inicialização após a restauração em um banco novo. Guarde também a versão do código e o procedimento de configuração do ambiente.

Antes de criar a cópia, o utilitário verifica se a origem já possui `eventos_chamado` e `anexos` e exige a inclusão das tabelas existentes. Cópias de versões anteriores, com seis ou sete tabelas, continuam aceitas. Na primeira inicialização após a restauração, o servidor cria as tabelas ausentes. Para uma cópia com anexos, confira também a abertura de uma miniatura e o download da imagem armazenada no ambiente de teste.

## Preparação

Use Python 3.12 com as dependências do projeto e os clientes PostgreSQL `pg_dump` e `pg_restore` no `PATH`. Prefira os clientes da mesma versão principal do servidor. Execute os comandos no PowerShell a partir da raiz do projeto.

Escolha uma pasta privada, criptografada e **fora do projeto**, com permissões restritas à conta de backup e aos operadores autorizados. O arquivo contém conversas, hashes de senha e dados de usuários. A compressão do arquivo não cifra esses dados. Mantenha uma segunda cópia protegida em outro equipamento e defina prazos de retenção com a empresa.

O utilitário lê `DATABASE_URL` sem alterar o banco de origem. Use o proprietário das tabelas ou uma conta autorizada a ler todos os registros, inclusive com RLS. Use uma conexão direta ou um pool de sessão com host único, nome do banco, usuário, porta e TLS. A porta padrão é 5432. O programa exige no mínimo `sslmode=require` e aceita `verify-ca` ou `verify-full` com `sslrootcert`.

Se a URL ainda não estiver definida na janela atual, informe-a de forma oculta.

```powershell
$segredo = Read-Host "Conexão PostgreSQL de origem" -AsSecureString
$env:DATABASE_URL = [System.Net.NetworkCredential]::new('', $segredo).Password
```

## Criar e conferir a cópia

```powershell
python scripts/backup.py criar --diretorio "D:\Backups\Centro"
```

Cada execução gera uma pasta com data UTC e identificador exclusivo. O programa imprime o caminho de `centro.dump` após conferir os objetos e ler os blocos do arquivo. Preserve o arquivo `centro.dump.sha256` ao lado da cópia. Uma pasta sem esse comprovante deve ser tratada como incompleta.

Para reverificar uma cópia transferida, use o caminho completo informado na criação. A verificação não precisa de acesso ao servidor PostgreSQL.

```powershell
$arquivo = Read-Host "Caminho de centro.dump"
python scripts/backup.py verificar "$arquivo"
```

O SHA-256 detecta alterações quando a soma esperada é confiável. Quem consegue adulterar os dois arquivos também pode substituir essa soma. Restaure apenas cópias de origem confiável. [Referência do pg_restore sobre o conteúdo executado durante a restauração](https://www.postgresql.org/docs/current/app-pgrestore.html).

## Ensaiar em banco de teste isolado

1. Prepare um banco PostgreSQL **novo, descartável e vazio**, com esquema `public`, chamado `centro_teste` ou, por exemplo, `centro_teste_20261215`. Use uma conta que possa criar objetos apenas nesse ambiente. Não aponte o portal de produção para ele.
2. Mantenha `DATABASE_URL` configurada para identificação da origem. Informe a conexão exclusiva de teste abaixo. O nome confirmado precisa corresponder ao destino e ser diferente do nome de origem.

```powershell
$destino = Read-Host "Conexão do banco de teste vazio" -AsSecureString
$env:TEST_DATABASE_URL = [System.Net.NetworkCredential]::new('', $destino).Password
python scripts/backup.py testar-restauracao "$arquivo" --confirmar-banco centro_teste
```

3. O comando verifica a cópia e o destino, restaura em transação única, confere a proteção por linha das tabelas da cópia e valida se as três sequências podem gerar IDs acima dos existentes. Não cria nem apaga bancos. Se a conferência posterior falhar, o banco de teste pode já conter os dados restaurados.
4. Compare uma amostra de protocolos, eventos de status, conversas, avisos e registros com a situação na data da cópia. Registre o resultado, o tempo gasto e a versão usada. Elimine o ambiente de teste conforme o procedimento da empresa. A ferramenta não substitui um ensaio periódico nem promove a cópia para produção.

## Agendamento opcional no Windows

No Agendador de Tarefas, use uma conta dedicada, indique o caminho absoluto do Python e a raiz do projeto no campo **Iniciar em**. Como argumentos, use `scripts/backup.py criar --diretorio "D:\Backups\Centro"`. Defina a frequência segundo a perda de dados tolerada e evite execuções sobrepostas. Nenhuma tarefa é instalada automaticamente.

Para essa conta, configure uma URL **sem senha** em `DATABASE_URL` e guarde as credenciais no [arquivo de senhas do PostgreSQL](https://www.postgresql.org/docs/current/libpq-pgpass.html) em `%APPDATA%\postgresql\pgpass.conf`, protegido por permissões do Windows. A janela de PowerShell da sessão interativa não fornece variáveis ao Agendador.

Monitore o código de saída da tarefa e a idade da última cópia íntegra. Zero indica sucesso. Trate qualquer outro código como falha. Faça um ensaio com uma conta de teste antes de considerar o agendamento operacional. Os comandos estão baseados nos clientes [pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html) e [pg_restore](https://www.postgresql.org/docs/current/app-pgrestore.html).
