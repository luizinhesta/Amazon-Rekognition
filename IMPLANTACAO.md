# Implantação manual pelo console da AWS

Este guia descreve, passo a passo, como implantar a aplicação **AI Movie Recognition – Amazon Rekognition** usando somente o **Console de Gerenciamento da AWS**. Não existe CloudFormation, Terraform, CDK nem script que crie recursos na conta. Tudo é criado por você, na ordem abaixo.

- **Região:** `us-east-1` (N. da Virgínia). Use a mesma região em todos os serviços.
- **Runtime das Lambdas:** Python 3.12, arquitetura `x86_64`.
- **Sem dependências de terceiros:** as Lambdas usam apenas o `boto3` que já vem no runtime. Não há layers.
- **Operações do Rekognition Video usadas:** `StartCelebrityRecognition`, `GetCelebrityRecognition`, `StartFaceDetection` e `GetFaceDetection`.

> Os custos do Rekognition Video são cobrados por minuto de vídeo analisado, e cada vídeo gera duas análises (celebridades e rostos). Mantenha o limite de duração baixo e use o interruptor de uploads (seção 15) para bloquear novos envios quando não estiver testando.

---

## 1. Visão geral da ordem de implantação

| Etapa | O que criar | Por que nesta ordem |
|---|---|---|
| 2 | Nomes e variáveis de apoio | Os JSONs de `iam/` usam esses valores. |
| 3 | Bucket S3 do frontend | Origem do CloudFront. |
| 4 | Bucket S3 de processamento | Recebe uploads, resultados e retratos. |
| 5 | CloudFront com OAC | Gera o domínio usado no CORS e na API. |
| 6 | CORS do bucket de processamento | Precisa do domínio do CloudFront. |
| 7 | Tabela DynamoDB e item `CONFIG` | Usada por todas as Lambdas. |
| 8 | Tópico SNS | Seu ARN entra no papel do Rekognition e nas Lambdas. |
| 9 | Papel de serviço do Rekognition | Permite ao Rekognition publicar no SNS. |
| 10 | Papéis IAM das três Lambdas | Necessários antes de criar as funções. |
| 11 | Empacotamento e criação das três Lambdas | Código e variáveis de ambiente. |
| 12 | Permissões baseadas em recurso e gatilhos (SNS e S3) | A conexão entre os serviços e as Lambdas. |
| 13 | API Gateway (HTTP API) | Expõe a API_Backend. |
| 14 | Publicação do frontend | Ajusta `config.js` e envia os arquivos. |
| 15 | Interruptor `uploadsEnabled` | Liga e desliga os envios. |
| 16 | Verificação final | Confere o fluxo completo. |

---

## 2. Nomes e valores de apoio

Defina os nomes antes de começar e anote os valores gerados. Os nomes de bucket S3 são globais, então acrescente algo único (por exemplo, o ID da conta).

| Item | Nome definido | Como aparece nos JSONs de `iam/` |
|---|---|---|
| ID da conta AWS | seu ID de 12 dígitos | `<ACCOUNT_ID>` (único valor a substituir nos nomes) |
| Região | `us-east-1` | fixo nos arquivos |
| Bucket do frontend | `arv-frontend-<ACCOUNT_ID>` | `arv-frontend-<ACCOUNT_ID>` |
| Bucket de processamento | `arv-processamento-<ACCOUNT_ID>` | `arv-processamento-<ACCOUNT_ID>` |
| Tabela DynamoDB | `arv-status` | fixo |
| Tópico SNS (o nome **deve** começar com `AmazonRekognition`) | `AmazonRekognition-arv-conclusao` | fixo |
| Papel de serviço do Rekognition | `arv-rekognition-sns-role` | fixo |
| Papéis das Lambdas | `arv-api-role`, `arv-validadora-role`, `arv-resultados-role` | não aparecem nos JSONs |
| Função API | `arv-api` | fixo |
| Função Validadora | `arv-validadora` | fixo |
| Função Resultados | `arv-resultados` | fixo |
| Domínio do site (domínio próprio no Route 53) | ex.: `rekognition-filmes.exemplo.com.br` (use o seu) | `<DOMINIO_SITE>` |
| ID da distribuição (gerado na etapa 5) | ex.: `E1ABCDEF123456` | `<ID_DISTRIBUICAO_CLOUDFRONT>` |

**Como usar os JSONs de `iam/`:** os nomes dos recursos já estão preenchidos. Abra cada arquivo no editor, copie o conteúdo, substitua os placeholders que restam (`<ACCOUNT_ID>`, `<DOMINIO_SITE>` e `<ID_DISTRIBUICAO_CLOUDFRONT>`) e cole no console. Não grave os valores reais de volta no repositório. Se você mudar algum nome da tabela acima, ajuste também os JSONs e os trechos deste guia que o citam.

---

## 3. Bucket S3 do frontend

1. Console → **S3** → **Criar bucket**.
2. **Nome:** o valor de `arv-frontend-<ACCOUNT_ID>`. **Região:** `us-east-1`.
3. **Propriedade de objetos:** ACLs desabilitadas (recomendado).
4. **Bloquear todo o acesso público:** mantenha **marcado** (Block Public Access habilitado, Requisito 6.1).
5. Criptografia padrão SSE-S3 e versionamento desabilitado (padrões).
6. **Criar bucket**. Ainda não aplique a política de bucket: ela depende do ID da distribuição (etapa 5).

## 4. Bucket S3 de processamento

1. **Criar bucket** com o nome `arv-processamento-<ACCOUNT_ID>`, região `us-east-1`.
2. Mantenha **Block Public Access totalmente habilitado** (Requisito 6.2).
3. Após criar, abra o bucket e crie três pastas: `uploads/`, `results/` e `portraits/`.
   - `portraits/` é opcional. Se quiser fotos oficiais dos atores, envie arquivos `portraits/{celebrityId}.jpg` de imagens que você tenha direito de usar. Sem elas, o frontend recorta o rosto do próprio vídeo.
4. Opcional, recomendado para custo: aba **Gerenciamento** → **Criar regra de ciclo de vida** com estes valores:
   - **Nome da regra:** `expirar-uploads`.
   - **Escopo:** **Limitar o escopo desta regra usando um ou mais filtros** (nunca "todos os objetos", para não apagar `results/` e `portraits/`).
   - **Prefixo:** `uploads/`. Sem tags e sem filtro de tamanho.
   - **Ação:** marque somente **Expirar versões atuais de objetos**, com **7 dias** após a criação do objeto. Confirme o aviso do console e crie a regra.
   - **Efeito:** o S3 apaga o MP4 original de `uploads/` depois do prazo (em geral até cerca de 24 horas depois), sem possibilidade de recuperação. O player usa esse MP4, então o vídeo deixa de tocar. O JSON em `results/` e o registro no DynamoDB permanecem. Para guardar os vídeos por mais tempo, aumente os dias ou não crie a regra.
5. **Não** configure CORS nem notificações agora. Isso é feito nas etapas 6 e 12.


![Buckets arv-frontend e arv-processamento criados em us-east-1](<imagens/imagem (6).png>)

*Figura: Buckets arv-frontend e arv-processamento criados em us-east-1*

![Bucket de processamento com as pastas portraits/, results/ e uploads/](<imagens/imagem (15).png>)

*Figura: Bucket de processamento com as pastas portraits/, results/ e uploads/*

## 5. CloudFront com Origin Access Control (OAC) e domínio próprio

O site é publicado em `https://<DOMINIO_SITE>`, usando uma zona hospedada do Route 53 do seu domínio (`<DOMINIO_SITE>`). O console do CloudFront usa um assistente em etapas. Os campos abaixo seguem esse assistente.

1. Console → **CloudFront** → **Criar distribuição**. Na etapa **Choose a plan**, escolha o plano mais barato que atenda (uso pessoal).
2. Etapa **Get started**:
   - **Distribution name:** `arv-frontend-<ACCOUNT_ID>` (é só uma tag e pode ser alterada depois).
   - **Description:** vazia.
   - **Distribution type:** **Single website configuration**.
   - **Route 53 managed domain:** `<DOMINIO_SITE>` (somente o nome, sem `https://` e sem barra) e **Check domain**. O CloudFront emite o certificado TLS e cadastra o nome como nome alternativo (CNAME) da distribuição. O assistente cria um registro CNAME de validação do certificado (`_xxxx...`) na zona. **Não apague esse registro**, ele é necessário para a validação e a renovação do certificado.
3. Etapa **Specify origin**:
   - **Origin type:** **Amazon S3**.
   - **S3 origin:** **Browse S3** → bucket `arv-frontend-<ACCOUNT_ID>` (endpoint S3 normal, não o endpoint de site estático).
   - **Origin path:** vazio.
   - **Allow private S3 bucket access to CloudFront:** marcado (é o OAC). Se o assistente oferecer atualizar a política do bucket, aceite e confira depois a política (veja abaixo).
   - **Cache settings:** recomendação padrão (equivale ao `CachingOptimized`).
4. Etapa **Enable security**: **WAF desabilitado** (uso pessoal), porque ele gera custo mensal.
5. Etapa **Get TLS certificate**: nada a configurar além do domínio informado na etapa 2.
6. Etapa **Review and create** → **Criar distribuição**. Ao final, o console pode exibir um botão **Copy policy** com a política sugerida do bucket.
7. Anote o **ID da distribuição**. O acesso ao site será por `https://<DOMINIO_SITE>`.
8. Depois da criação, confira em **General** → **Settings** → **Edit**: **Default root object** = `index.html`. Em **Behaviors**, confira **Viewer protocol policy** = **Redirect HTTP to HTTPS** e métodos permitidos `GET, HEAD`.

### Trocar o domínio depois de criar a distribuição

Se você informou outro nome no assistente (por exemplo, o domínio da zona) e quer usar `<DOMINIO_SITE>`, ajuste na distribuição:

1. **CloudFront** → distribuição → aba **General** → seção **Domains and certificate** → **Manage**.
2. Adicione `<DOMINIO_SITE>` e remova o domínio antigo. O console avisa **DNS not pointing** enquanto o registro A não existir. Isso é esperado e some depois do registro DNS (próxima seção).
3. O **Active certificate** precisa cobrir o novo nome. Um certificado emitido só para o domínio antigo não vale para `<DOMINIO_SITE>`. Se o console não emitir um novo certificado sozinho, solicite um no **ACM**, na região **us-east-1**, para `<DOMINIO_SITE>` (ou um curinga como `*.<ZONA>`), valide por DNS criando o CNAME na zona e selecione-o na distribuição.
4. Salve e aguarde o status da distribuição voltar para **Deployed**.

> **Neste ambiente:** foi usado um certificado curinga (`*.<ZONA>`, por exemplo *.dev.exemplo.com) emitido no ACM em us-east-1 e validado por DNS. Em **Domains and certificate**, o domínio <DOMINIO_SITE> precisa aparecer na lista. Se a lista mostrar **No domains**, o certificado está associado, mas nenhum domínio foi cadastrado: clique em **Add domain** e informe <DOMINIO_SITE>.
### Registro DNS no Route 53

Em **Route 53** → **Zonas hospedadas** → `<DOMINIO_SITE>` → **Criar registro**. Se a zona hospedada tem o mesmo nome de `<DOMINIO_SITE>`, o nome do registro fica **vazio**. Se a zona for o domínio pai (por exemplo `exemplo.com.br` para o site `rekognition-filmes.exemplo.com.br`), preencha o nome do registro com a parte que falta (`rekognition-filmes`):

| Campo | Valor |
|---|---|
| Nome do registro | vazio, ou só o prefixo (ex.: `rekognition-filmes`), conforme o nome da zona |
| Tipo | `A` |
| Alias | Ligado |
| Rotear tráfego para | **Alias para distribuição do CloudFront** → a distribuição `arv-frontend-<ACCOUNT_ID>` |
| Política de roteamento | Simples |

A distribuição só aparece na lista depois que `<DOMINIO_SITE>` estiver cadastrado nela como nome alternativo. Se o assistente já criar esse registro, não crie outro. Para acesso por IPv6, crie também um registro `AAAA` igual. Se a zona for apenas do subdomínio, o DNS do domínio pai precisa ter um registro NS `dev` apontando para os quatro servidores `ns-...awsdns...` da zona.
![Zona hospedada no Route 53 com o registro do site](<imagens/imagem (4).png>)

*Figura: Zona hospedada no Route 53 com o registro do site*

![Registro do tipo A com alias apontando para a distribuição do CloudFront](<imagens/imagem (13).png>)

*Figura: Registro do tipo A com alias apontando para a distribuição do CloudFront*

### Política do bucket do frontend

1. Vá em **S3** → bucket `arv-frontend-<ACCOUNT_ID>` → **Permissões** → **Política do bucket** → **Editar**.
2. Cole o conteúdo de `iam/frontend-bucket-policy.json` com `arv-frontend-<ACCOUNT_ID>`, `<ACCOUNT_ID>` e `<ID_DISTRIBUICAO_CLOUDFRONT>` substituídos. Ela é equivalente à política sugerida pelo console: só o CloudFront dessa distribuição pode ler objetos (`s3:GetObject`).
3. Salve. Confirme que o Block Public Access continua habilitado.

> O acesso aos vídeos e resultados **não** passa pelo CloudFront. O navegador usa URLs pré-assinadas do bucket de processamento, geradas pela API.


![Distribuição do CloudFront habilitada, com o domínio alternativo e a origem no bucket do frontend](<imagens/imagem (17).png>)

*Figura: Distribuição do CloudFront habilitada, com o domínio alternativo e a origem no bucket do frontend*

![Detalhes da distribuição: domínio cloudfront.net, domínio próprio ativo e página inicial index.html](<imagens/imagem (7).png>)

*Figura: Detalhes da distribuição: domínio cloudfront.net, domínio próprio ativo e página inicial index.html*

## 6. CORS do bucket de processamento

O CORS permite que o navegador, a partir de `https://<DOMINIO_SITE>`, envie (`POST`) e leia (`GET`) objetos do bucket (Requisito 6.5).

> **Neste ambiente o console já aplicou uma configuração de CORS automaticamente**, e o CORS não foi configurado à mão. **Confira o que está aplicado antes de continuar.** Não presuma que a configuração automática atende ao projeto.

### Conferir

1. **S3** → `arv-processamento-<ACCOUNT_ID>` → **Permissões** → **CORS (Cross-origin resource sharing)**.
2. Verifique que existe uma regra equivalente à abaixo:
   - **AllowedOrigins:** exatamente `https://<DOMINIO_SITE>` (sem barra final, sem `*` e sem outras origens).
   - **AllowedMethods:** `GET` e `POST`.
   - **AllowedHeaders:** `*`.
   - **ExposeHeaders:** `ETag`.
   - **MaxAgeSeconds:** `3000`.
3. Se a configuração automática for diferente (origem `*`, outra origem, ou faltar `POST`), clique em **Editar** e substitua pelo conteúdo abaixo. O editor do console espera **somente a lista de regras**, o trecho que começa em `[` e termina em `]`. Este mesmo conteúdo está em `iam/processing-bucket-cors.json`, dentro de `CORSRules`.

```json
[
  {
    "AllowedOrigins": ["https://<DOMINIO_SITE>"],
    "AllowedMethods": ["GET", "POST"],
    "AllowedHeaders": ["*"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3000
  }
]
```

4. Se o console recusar esse formato com o erro `Policies must be valid JSON and the first byte must be '{'`, use o formato com a chave externa `CORSRules`, que começa em `{`:

```json
{
  "CORSRules": [
    {
      "AllowedOrigins": ["https://<DOMINIO_SITE>"],
      "AllowedMethods": ["GET", "POST"],
      "AllowedHeaders": ["*"],
      "ExposeHeaders": ["ETag"],
      "MaxAgeSeconds": 3000
    }
  ]
}
```

   Este é o formato exigido pelo console usado neste ambiente. Ele é o mesmo conteúdo de `iam/processing-bucket-cors.json`.
5. Salve.
## 7. Tabela DynamoDB e item `CONFIG`

1. Console → **DynamoDB** → **Tabelas** → **Criar tabela**.
2. **Nome:** `arv-status`. **Chave de partição:** `videoId` (tipo **String**). Sem chave de classificação.
3. **Configurações da tabela:** **Personalizar configurações** → **Modo de capacidade:** **Sob demanda**.
4. Mantenha a criptografia padrão. Não crie índices secundários (a Biblioteca usa `Scan`, adequado ao volume pessoal).
5. **Criar tabela**.
6. Crie o item de configuração (veja a seção 15 para detalhes): **Explorar itens da tabela** → **Criar item** → `videoId` = `CONFIG` e `uploadsEnabled` (Booleano) = `true`.

Anote o ARN da tabela, se quiser conferir as políticas depois.


![Tabela arv-status ativa, com chave de partição videoId e capacidade sob demanda](<imagens/imagem (12).png>)

*Figura: Tabela arv-status ativa, com chave de partição videoId e capacidade sob demanda*

## 8. Tópico SNS

1. Console → **SNS** → **Tópicos** → **Criar tópico**.
2. **Tipo:** **Padrão**. O console pode abrir com **FIFO** selecionado. Troque para **Padrão**, porque o Rekognition não publica em tópico FIFO e o tipo não pode ser alterado depois. Ao trocar, os campos de FIFO (alto throughput e eliminação de duplicação) somem.
3. **Nome:** `AmazonRekognition-arv-conclusao` (o prefixo `AmazonRekognition` é obrigatório para o papel de serviço do Rekognition funcionar). Deixe **Nome de exibição** vazio e **Maximum message size** em `256` KiB.
4. Deixe como estão Criptografia, Política de acesso, Política de arquivamento, Registro em log, Tags e Rastreamento ativo.
5. **Criar tópico** e anote o ARN, no formato `arn:aws:sns:us-east-1:<ACCOUNT_ID>:AmazonRekognition-arv-conclusao`.
6. A política de acesso do tópico será editada na etapa 9, depois de o papel existir.

## 9. Papel de serviço do Rekognition e política do tópico

O Rekognition Video não publica no SNS com as credenciais da Lambda. Ele assume um papel próprio, informado em `NotificationChannel.RoleArn`.

### 9.1 Criar o papel

1. Console → **IAM** → **Funções** → **Criar função**.
2. **Tipo de entidade confiável:** **Política de confiança personalizada**. Cole `iam/rekognition-service-role-trust.json` (com `<ACCOUNT_ID>` substituído). Ele permite que `rekognition.amazonaws.com` assuma o papel, limitado à sua conta.
3. **Avançar** sem anexar políticas gerenciadas. **Nome da função:** `arv-rekognition-sns-role`. **Criar função**.
4. Abra a função → **Adicionar permissões** → **Criar política em linha** → aba **JSON** → cole `iam/rekognition-service-role-policy.json` (com região, conta e nome do tópico substituídos). Nome sugerido: `publicar-no-topico-sns`.
5. Anote o ARN do papel: `arn:aws:iam::<ACCOUNT_ID>:role/arv-rekognition-sns-role`.

### 9.2 Política de acesso do tópico SNS

1. **SNS** → tópico → **Editar** → **Política de acesso**.
2. Substitua o conteúdo por `iam/sns-topic-access-policy.json` (com placeholders substituídos). Ele permite `sns:Publish` somente ao papel do Rekognition e nega publicações sem TLS.
3. Salve.

> A entrega do SNS para a Lambda não depende desta política. Ela depende da permissão baseada em recurso da Lambda (seção 12.1).

## 10. Papéis IAM das três Lambdas

As três funções usam papéis **distintos**, com permissões mínimas por ARN e prefixo (Requisito 11.2). Você vai criar **três papéis**, um de cada vez, seguindo o mesmo roteiro. Em cada papel você usa dois arquivos de `iam/`:

- **Política de confiança:** é sempre o mesmo arquivo, `iam/lambda-trust-policy.json`. Ela permite que `lambda.amazonaws.com` assuma o papel.
- **Política de permissões (em linha):** muda a cada papel e está indicada em cada passo abaixo.

Em todos os arquivos, substitua `<ACCOUNT_ID>` pelo ID da sua conta antes de colar no console. Não grave o valor real de volta no repositório.

> O arquivo `iam/api-role-policy.json` tem também o placeholder `<ID_COLECAO>`, usado só na pesquisa facial opcional (seção 18). Se você não vai usar essa evolução, troque por `amazon-rekognition-video-faces` para o JSON ficar válido.

### Política de confiança (igual nos três papéis)

Este é o conteúdo de `iam/lambda-trust-policy.json`. Cole-o no passo 2 de cada papel (10.1, 10.2 e 10.3), trocando `<ACCOUNT_ID>` pelo ID da sua conta. Ele só permite que o serviço Lambda use o papel e não concede nenhuma permissão.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "PermitirAssumeRoleDoLambda",
      "Effect": "Allow",
      "Principal": { "Service": "lambda.amazonaws.com" },
      "Action": "sts:AssumeRole",
      "Condition": {
        "StringEquals": { "aws:SourceAccount": "<ACCOUNT_ID>" }
      }
    }
  ]
}
```

### 10.1 Papel da função API: `arv-api-role`

1. **IAM** → **Funções** → **Criar função**.
2. **Tipo de entidade confiável:** **Política de confiança personalizada**. Cole o conteúdo de `iam/lambda-trust-policy.json` (com `<ACCOUNT_ID>` substituído).
3. **Avançar**, sem anexar políticas gerenciadas.
4. **Nome da função:** `arv-api-role`. **Criar função**.
5. Abra o papel `arv-api-role` → **Adicionar permissões** → **Criar política em linha** → aba **JSON**.
6. Cole o conteúdo de `iam/api-role-policy.json` (com os placeholders substituídos).
7. **Avançar**, nome da política `permissoes-arv-api`, **Criar política**.

### 10.2 Papel da função Validadora: `arv-validadora-role`

Agora faça exatamente os mesmos passos do 10.1, trocando só estes itens:

- **Nome da função (passo 4):** `arv-validadora-role`.
- **Arquivo de permissões (passo 6):** `iam/validator-role-policy.json`.
- **Nome da política (passo 7):** `permissoes-arv-validadora`.

A política de confiança (passo 2) continua sendo `iam/lambda-trust-policy.json`.

### 10.3 Papel da função Resultados: `arv-resultados-role`

Faça de novo os mesmos passos do 10.1, trocando só estes itens:

- **Nome da função (passo 4):** `arv-resultados-role`.
- **Arquivo de permissões (passo 6):** `iam/results-role-policy.json`.
- **Nome da política (passo 7):** `permissoes-arv-resultados`.

A política de confiança (passo 2) continua sendo `iam/lambda-trust-policy.json`.

### 10.4 Conferência

| Papel | Política de confiança | Política em linha (arquivo) | Usado na função |
|---|---|---|---|
| `arv-api-role` | `iam/lambda-trust-policy.json` | `iam/api-role-policy.json` | `arv-api` |
| `arv-validadora-role` | `iam/lambda-trust-policy.json` | `iam/validator-role-policy.json` | `arv-validadora` |
| `arv-resultados-role` | `iam/lambda-trust-policy.json` | `iam/results-role-policy.json` | `arv-resultados` |

Ao final, a lista de funções do IAM deve mostrar os três papéis, cada um com uma política em linha.

### 10.5 O que cada papel pode fazer

- **API:** `s3:PutObject` em `uploads/*` (necessário porque o POST pré-assinado é assinado com as credenciais do papel), `s3:GetObject` em `uploads/*`, `results/*`, `portraits/*`, `s3:ListBucket` limitado a esses prefixos (para distinguir objeto inexistente), `dynamodb:GetItem` e `dynamodb:Scan` na tabela e logs da própria função.
- **Validadora:** `s3:GetObject` e `s3:DeleteObject` em `uploads/*`, `dynamodb:GetItem/PutItem/UpdateItem`, `rekognition:StartCelebrityRecognition` e `rekognition:StartFaceDetection`, `iam:PassRole` **apenas** para o papel do Rekognition (condição `iam:PassedToService = rekognition.amazonaws.com`) e logs da própria função. O Rekognition lê o vídeo no S3 com as permissões de `GetObject` do chamador, por isso esse acesso é necessário.
- **Resultados:** `s3:PutObject` em `results/*`, `dynamodb:GetItem/UpdateItem`, `rekognition:GetCelebrityRecognition` e `rekognition:GetFaceDetection` e logs da própria função.

> Os grupos de logs `/aws/lambda/<nome-da-função>` são criados automaticamente na primeira execução (as políticas incluem `logs:CreateLogGroup`).


![Os quatro papéis IAM do projeto: três das Lambdas e um do Rekognition](<imagens/imagem (5).png>)

*Figura: Os quatro papéis IAM do projeto: três das Lambdas e um do Rekognition*

![Papel arv-api-role com a política permissoes-arv-api](<imagens/imagem (14).png>)

*Figura: Papel arv-api-role com a política permissoes-arv-api*

---
## 11. Empacotamento e criação das Lambdas

### 11.1 Estrutura do pacote

O código importa `common` com `from common import ...` e cada função importa o próprio pacote (`validator`, `results`). Por isso, **em cada zip, a pasta `common/` deve ficar na raiz**, ao lado da pasta da função:

```
arv-validadora.zip
├── common/
│   ├── __init__.py
│   ├── config.py
│   ├── ddb.py
│   ├── log.py
│   └── tokens.py
└── validator/
    ├── handler.py
    ├── mp4.py
    └── rules.py
```

Não coloque `backend/` como pasta raiz do zip, e não inclua `backend/tests/`.

| Função | Pastas na raiz do zip | Handler |
|---|---|---|
| `arv-api` | `common/` e `api/` | `api.handler.lambda_handler` |
| `arv-validadora` | `common/` e `validator/` | `validator.handler.lambda_handler` |
| `arv-resultados` | `common/` e `results/` | `results.handler.lambda_handler` |

### 11.2 Gerar os zips (Windows)

Os zips são gravados em `backend/dist/`, dentro do projeto. Essa pasta e os arquivos `*.zip` estão no `.gitignore`, então os pacotes não sobem para o repositório.

Execute no PowerShell, **dentro da pasta `backend/`** do repositório. O comando `tar` do Windows 10/11 gera um zip com separadores `/`, aceitos pelo Lambda, e `--exclude` evita incluir `__pycache__`:

```powershell
New-Item -ItemType Directory -Force dist | Out-Null
tar -a -c -f dist\arv-api.zip        --exclude=__pycache__ --exclude=.gitkeep common api
tar -a -c -f dist\arv-validadora.zip --exclude=__pycache__ --exclude=.gitkeep common validator
tar -a -c -f dist\arv-resultados.zip --exclude=__pycache__ --exclude=.gitkeep common results
```

Cada comando cria um `.zip` com as pastas indicadas na raiz. Para conferir o conteúdo:

```powershell
tar -tf dist\arv-validadora.zip
```

O resultado esperado são entradas começando por `common/` e `validator/`, sem prefixo `backend/` e sem `dist/`.

Se refizer os zips depois de alterar o código, rode os comandos de novo e reenvie o arquivo na Lambda (seção 11.3).

> Evite `Compress-Archive` no Windows PowerShell 5.1: ele grava caminhos com barra invertida, e o Lambda não encontra os módulos (`No module named 'common'`).
### 11.3 Criar as três funções Lambda

Você vai criar **três funções**: `arv-api`, `arv-validadora` e `arv-resultados`. Primeiro faça a `arv-api` seguindo o passo a passo completo abaixo. Depois, na seção 11.3.2, repita os mesmos passos para as outras duas, trocando só os valores da tabela.

**Antes de começar, confira:**
- Os três papéis do IAM existem, com as permissões que você criou na seção 10.
- Os três zips estão em `backend/dist/` (seção 11.2).
- Você tem o ID da conta (`<ACCOUNT_ID>`) e o endereço do site (`<DOMINIO_SITE>`).

#### 11.3.1 Função API: `arv-api` (exemplo completo)

1. Console → **Lambda** → **Criar função**. Escolha **Criar do zero** (em inglês, **Author from scratch**).
2. Em **Informações básicas**, preencha:
   - **Nome da função:** `arv-api`.
   - **Runtime:** **Python 3.12**.
   - **Arquitetura:** **x86_64**.
3. **Permissões:** expanda **Alterar função de execução padrão** → escolha **Usar uma função existente** → no campo **Função existente**, selecione `arv-api-role`. Essa é a função de execução (papel IAM) criada na seção 10, com as permissões da API (S3, DynamoDB e logs). Não deixe o console criar um papel novo, porque ele não teria essas permissões.
4. Deixe o restante como está e clique em **Criar função**.
5. Na aba **Código**, clique em **Fazer upload de** → **Arquivo .zip** → **Carregar** → selecione `backend/dist/arv-api.zip` → **Salvar**. Aguarde a mensagem de sucesso. O zip traz o código da função e a pasta `common/`.
6. Ainda na aba **Código**, role até **Configurações de runtime** → **Editar** → em **Manipulador**, digite `api.handler.lambda_handler` → **Salvar**. O handler tem o formato `pasta.arquivo.função`. Se estiver errado, aparece o erro `Unable to import module`.
7. Vá em **Configuração** → **Configuração geral** → **Editar**. Em **Memória** coloque `256` MB e em **Tempo limite** coloque `0` min `15` s → **Salvar**.
8. Vá em **Configuração** → **Variáveis de ambiente** → **Editar** → **Adicionar variável de ambiente** para cada linha abaixo → **Salvar**:

| Chave | Valor |
|---|---|
| `BUCKET_PROC` | `arv-processamento-<ACCOUNT_ID>` |
| `TABLE_NAME` | `arv-status` |
| `CORS_ORIGIN` | `https://<DOMINIO_SITE>` (sem barra no final) |

Os nomes das chaves diferenciam maiúsculas de minúsculas. As demais variáveis da API são opcionais e ficam com o valor padrão (seção 11.4).

9. **Conferir:** em **Configuração** → **Permissões**, o campo **Nome da função** deve mostrar `arv-api-role`. Em **Configurações de runtime**, o handler deve ser `api.handler.lambda_handler`. Em **Variáveis de ambiente**, as três chaves devem aparecer.

#### 11.3.2 Agora faça o mesmo para as outras duas funções

Repita os passos de 1 a 9 do 11.3.1 para `arv-validadora` e depois para `arv-resultados`. Em cada passo, use o valor da coluna da função que está criando:

| Passo | Item | `arv-validadora` | `arv-resultados` |
|---|---|---|---|
| 2 | Nome da função | `arv-validadora` | `arv-resultados` |
| 2 | Runtime e arquitetura | Python 3.12, x86_64 | Python 3.12, x86_64 |
| 3 | Função existente (papel IAM com as permissões) | `arv-validadora-role` | `arv-resultados-role` |
| 5 | Arquivo zip | `backend/dist/arv-validadora.zip` | `backend/dist/arv-resultados.zip` |
| 6 | Manipulador | `validator.handler.lambda_handler` | `results.handler.lambda_handler` |
| 7 | Memória | `256` MB | `512` MB |
| 7 | Tempo limite | `1` min `0` s (60 s) | `5` min `0` s (300 s) |

Variáveis de ambiente do passo 8:

| Chave | `arv-validadora` | `arv-resultados` |
|---|---|---|
| `BUCKET_PROC` | `arv-processamento-<ACCOUNT_ID>` | `arv-processamento-<ACCOUNT_ID>` |
| `TABLE_NAME` | `arv-status` | `arv-status` |
| `SNS_TOPIC_ARN` | `arn:aws:sns:us-east-1:<ACCOUNT_ID>:AmazonRekognition-arv-conclusao` | (não usar) |
| `REKOGNITION_ROLE_ARN` | `arn:aws:iam::<ACCOUNT_ID>:role/arv-rekognition-sns-role` | (não usar) |

Observações:
- Na `arv-validadora`, se mudar `MAX_FILE_BYTES` na API, use o mesmo valor aqui (seção 11.4).
- Na `arv-resultados`, `TOLERANCE_MS`, `MIN_CONFIDENCE` e `MIN_IOU` são opcionais e ficam com o padrão.
- A `arv-validadora` lê trechos do MP4 pelo S3. A `arv-resultados` faz coleta paginada e correlação, por isso tem mais memória e mais tempo.

#### 11.3.3 Permissões que ainda faltam (seção 12)

O papel que você escolhe no passo 3 dá permissões **à função** (o que ela pode acessar). Falta a permissão no sentido contrário, de quem **pode chamar a função**: o SNS chamando a `arv-resultados` e o S3 chamando a `arv-validadora`. Essas permissões são configuradas na função, em **Permissões → Instruções de política baseada em recursos**, e estão na seção 12. Não precisam ser feitas agora.

#### 11.3.4 Conferência final

Em **Lambda → Funções**, devem aparecer `arv-api`, `arv-validadora` e `arv-resultados`, todas com Python 3.12. Compare o papel, o handler, a memória e o tempo limite de cada uma com a tabela do 11.3.2.

![As três funções Lambda em Python 3.12](<imagens/imagem (8).png>)

*Figura: As três funções Lambda em Python 3.12*

![Código da função arv-api no editor do console](<imagens/imagem (9).png>)

*Figura: Código da função arv-api no editor do console*

### 11.4 Variáveis de ambiente por função

Os nomes e valores padrão vêm de `backend/common/config.py`. Variáveis ausentes ou inválidas usam o padrão da coluna "Padrão". Os nomes de variável são sensíveis a maiúsculas.

**API (`arv-api`)**

| Variável | Obrigatória | Valor | Padrão |
|---|---|---|---|
| `BUCKET_PROC` | Sim | Nome do bucket de processamento | (vazio) |
| `TABLE_NAME` | Sim | Nome da tabela DynamoDB | (vazio) |
| `CORS_ORIGIN` | Sim | `https://<DOMINIO_SITE>` (sem barra final) | (vazio: sem cabeçalho CORS) |
| `MAX_FILE_BYTES` | Não | Tamanho máximo do upload em bytes | `104857600` (100 MiB) |
| `MAX_DURATION_SECONDS` | Não | Duração máxima informada em `GET /config` | `120` |
| `URL_EXPIRES` | Não | Validade das URLs GET em segundos (máximo `3600`) | `3600` |
| `FACE_SEARCH_ENABLED` | Não | `true` liga a pesquisa facial em coleção (seção 18) | desligado |
| `COLLECTION_ID` | Não | ID da coleção do Rekognition (seção 18) | `amazon-rekognition-video-faces` |
| `SNS_TOPIC_ARN` | Só com pesquisa facial | ARN do tópico `AmazonRekognition-...` | (vazio) |
| `REKOGNITION_ROLE_ARN` | Só com pesquisa facial | ARN do papel `arv-rekognition-sns-role` | (vazio) |

**Validadora (`arv-validadora`)**

| Variável | Obrigatória | Valor | Padrão |
|---|---|---|---|
| `BUCKET_PROC` | Sim | Nome do bucket de processamento | (vazio) |
| `TABLE_NAME` | Sim | Nome da tabela DynamoDB | (vazio) |
| `SNS_TOPIC_ARN` | Sim | ARN do tópico `AmazonRekognition-...` | (vazio) |
| `REKOGNITION_ROLE_ARN` | Sim | ARN do papel `arv-rekognition-sns-role` | (vazio) |
| `MAX_FILE_BYTES` | Não | Mesmo valor da API | `104857600` |
| `MAX_DURATION_SECONDS` | Não | Duração máxima em segundos | `120` |

**Resultados (`arv-resultados`)**

| Variável | Obrigatória | Valor | Padrão |
|---|---|---|---|
| `BUCKET_PROC` | Sim | Nome do bucket de processamento | (vazio) |
| `TABLE_NAME` | Sim | Nome da tabela DynamoDB | (vazio) |
| `TOLERANCE_MS` | Não | Tolerância temporal da correlação (ms) | `500` |
| `MIN_CONFIDENCE` | Não | Confiança mínima de celebridade (0 a 100) | `90` |
| `MIN_IOU` | Não | IoU mínimo da associação | `0.3` |

> Mantenha `MAX_FILE_BYTES` igual na API e na Validadora. A API recusa o upload no limite que ela conhece e inclui esse limite no POST pré-assinado (`content-length-range`). A Validadora confere o tamanho real do objeto. O `config.js` do frontend traz limites iniciais diferentes, mas o `app.js` os substitui pelos valores de `GET /config`.

---


![Variáveis de ambiente da função arv-api](<imagens/imagem (19).png>)

*Figura: Variáveis de ambiente da função arv-api*

## 12. Permissões baseadas em recurso e gatilhos

Tanto o SNS quanto o S3 são **serviços externos** que precisam de autorização para invocar uma Lambda. Essa autorização fica na **política baseada em recurso da própria função** (aba **Permissões**), e não nos papéis IAM. Sem ela, o gatilho falha em silêncio ou o console recusa a configuração.

### 12.1 SNS invocando a `arv-resultados`

Quando o Rekognition termina a análise, ele avisa o tópico SNS, e o SNS chama a função `arv-resultados`. Para isso são necessárias duas coisas: a permissão na função (parte A) e a assinatura do tópico (parte B).

#### Parte A: permissão na função

1. **Lambda** → `arv-resultados` → **Configuração** → **Permissões** → role até **Instruções de política baseada em recursos** → **Adicionar permissões**.
2. Escolha **Serviço da AWS** e preencha:
   - **Serviço:** SNS.
   - **ID da instrução:** `permitir-sns-topico-rekognition`.
   - **ARN de origem (Source ARN):** `arn:aws:sns:us-east-1:<ACCOUNT_ID>:AmazonRekognition-arv-conclusao`.
   - **Ação:** `lambda:InvokeFunction`.
3. **Salvar**. A instrução equivale a:

```json
{
  "Sid": "permitir-sns-topico-rekognition",
  "Effect": "Allow",
  "Principal": { "Service": "sns.amazonaws.com" },
  "Action": "lambda:InvokeFunction",
  "Resource": "arn:aws:lambda:us-east-1:<ACCOUNT_ID>:function:arv-resultados",
  "Condition": {
    "ArnLike": { "AWS:SourceArn": "arn:aws:sns:us-east-1:<ACCOUNT_ID>:AmazonRekognition-arv-conclusao" }
  }
}
```

Se o console não oferecer o serviço SNS nessa tela, use **Criar uma política do zero** e cole o JSON acima.

#### Parte B: assinatura do tópico

1. **SNS** → **Tópicos** → `AmazonRekognition-arv-conclusao` → **Criar assinatura**.
2. **Protocolo:** **AWS Lambda**.
3. **Endpoint:** `arn:aws:lambda:us-east-1:<ACCOUNT_ID>:function:arv-resultados`.
4. **Criar assinatura**.

> **Atalho:** em **Lambda** → `arv-resultados` → **Adicionar gatilho** → **SNS** → escolha o tópico, o console cria a assinatura e a permissão ao mesmo tempo. Foi esse o caminho usado neste ambiente. Depois de usar o atalho, confira a instrução em **Permissões** (veja abaixo).

#### Conferência

- No tópico SNS, aba **Assinaturas**: deve haver 1 assinatura com protocolo **LAMBDA**, endpoint com o ARN da `arv-resultados` e status **Confirmado**. Para Lambda não chega e-mail de confirmação.
- Na função `arv-resultados`, o diagrama de **Visão geral da função** mostra **SNS** ligado como gatilho.
- Em **Configuração** → **Permissões** → **Instruções de política baseada em recursos**, deve existir uma instrução com principal `sns.amazonaws.com` e ação `lambda:InvokeFunction`.
### 12.2 S3 invocando a `arv-validadora`

Quando um vídeo chega em `uploads/`, o S3 chama a função `arv-validadora`. Para isso, a função precisa autorizar o S3. Esta permissão precisa existir **antes** da notificação de eventos do bucket (12.3), senão o console recusa a configuração com o erro "Unable to validate the following destination configurations".

1. **Lambda** → `arv-validadora` → **Configuração** → **Permissões** → role até **Instruções de política baseada em recursos** → **Adicionar permissões**.
2. Escolha **Serviço da AWS** e preencha:
   - **Serviço:** S3.
   - **ID da instrução:** `permitir-s3-bucket-processamento`.
   - **ARN de origem:** `arn:aws:s3:::arv-processamento-<ACCOUNT_ID>`.
   - **ID da conta de origem:** `<ACCOUNT_ID>` (evita que outro bucket com o mesmo nome invoque a função).
   - **Ação:** `lambda:InvokeFunction`.
3. **Salvar**. A instrução equivale a:

```json
{
  "Sid": "permitir-s3-bucket-processamento",
  "Effect": "Allow",
  "Principal": { "Service": "s3.amazonaws.com" },
  "Action": "lambda:InvokeFunction",
  "Resource": "arn:aws:lambda:us-east-1:<ACCOUNT_ID>:function:arv-validadora",
  "Condition": {
    "StringEquals": { "AWS:SourceAccount": "<ACCOUNT_ID>" },
    "ArnLike": { "AWS:SourceArn": "arn:aws:s3:::arv-processamento-<ACCOUNT_ID>" }
  }
}
```

**Conferência:** a instrução com principal `s3.amazonaws.com` aparece na lista de **Instruções de política baseada em recursos** da `arv-validadora`.


![Política baseada em recurso da arv-validadora, que permite ao S3 invocar a função](<imagens/imagem (20).png>)

*Figura: Política baseada em recurso da arv-validadora, que permite ao S3 invocar a função*

### 12.3 Notificação de eventos do bucket de processamento

A notificação vale **somente** para o prefixo `uploads/` e o sufixo `.mp4` (Requisito 6.7). Isso evita que gravações em `results/` e `portraits/` disparem a validadora.

1. **S3** → `arv-processamento-<ACCOUNT_ID>` → **Propriedades** → role até **Notificações de eventos** → **Criar notificação de evento**.
2. **Nome do evento:** `UploadsMp4ParaLambdaValidadora`.
3. **Prefixo:** `uploads/`. **Sufixo:** `.mp4`.
4. **Tipos de evento:** **Todos os eventos de criação de objeto** (`s3:ObjectCreated:*`).
5. **Destino:** **Função do Lambda** → **Escolher entre as suas funções do Lambda** → `arv-validadora`.
6. **Salvar alterações**.

**Conferência:**
- Em **Notificações de eventos**, o evento `UploadsMp4ParaLambdaValidadora` aparece com prefixo `uploads/`, sufixo `.mp4` e destino `arv-validadora`.
- Na função `arv-validadora`, o diagrama de **Visão geral da função** mostra o **S3** ligado como gatilho.

`iam/processing-bucket-notification.json` mostra a configuração equivalente (referência). O console cria o mesmo resultado pelos campos acima.

> Atenção: a `arv-validadora` apaga os objetos rejeitados do prefixo `uploads/`. Esse evento é de remoção e não de criação, portanto não gera nova invocação. Nunca configure a notificação para o prefixo `results/`.


![Gatilho do S3 conectado à função arv-validadora](<imagens/imagem (10).png>)

*Figura: Gatilho do S3 conectado à função arv-validadora*

---
## 13. API Gateway (HTTP API)

O assistente de criação do API Gateway tem quatro etapas: **Configurar API**, **Configurar rotas**, **Definir estágios** e **Analisar e criar**. Tudo é feito dentro dele, de uma vez. Não há como criar a API vazia e adicionar as rotas depois sem retrabalho, então siga as etapas abaixo na ordem.

### Etapa 1: Configurar API

1. Console → **API Gateway** → **Criar API** → em **API HTTP**, clique em **Construir**.
2. Em **Integrações**, clique em **Adicionar integração** e preencha:
   - **Tipo de integração:** **Lambda**.
   - **Região da AWS:** `us-east-1`.
   - **Função do Lambda:** `arv-api`.
   - **Versão do payload:** `2.0` (padrão).
3. **Nome da API:** `arv-api`.
4. Clique em **Avançar**.

### Etapa 2: Configurar rotas

1. Se o console sugerir uma rota padrão, remova-a.
2. Crie as cinco rotas abaixo com **Adicionar rota**. Em cada linha, preencha **Método**, **Caminho do recurso** e **Destino da integração**:

| Método | Caminho do recurso | Destino da integração |
|---|---|---|
| `POST` | `/uploads` | `arv-api` |
| `GET` | `/videos` | `arv-api` |
| `GET` | `/videos/{videoId}` | `arv-api` |
| `GET` | `/config` | `arv-api` |
| `OPTIONS` | `/{proxy+}` | `arv-api` |

3. O campo **Destino da integração** é obrigatório em todas as linhas. Enquanto algum estiver vazio, o console mostra "Preencha todos os campos obrigatórios" e não deixa avançar. Selecione `arv-api` nas cinco.
4. A rota `OPTIONS` envia as requisições de pré-verificação do navegador (preflight) para a função, que responde com os cabeçalhos CORS.
5. Clique em **Avançar**.

### Etapa 3: Definir estágios

1. Mantenha o estágio `$default`, com **Implantação automática** habilitada.
2. Clique em **Avançar**.

### Etapa 4: Analisar e criar

1. Confira o nome (`arv-api`), a integração (Lambda `arv-api`) e as cinco rotas.
2. Clique em **Criar**.

### Depois de criar

1. **CORS:** **não configure** CORS no API Gateway (menu **CORS** da API). A função já envia `Access-Control-Allow-Origin` com o valor de `CORS_ORIGIN`, restrito ao endereço do site (Requisito 6.6). Se o API Gateway tiver CORS próprio, ele sobrescreve esse comportamento.
2. **Limitação (throttling):** recomendado para controle de custo e abuso. Vá em **Estágios** → `$default` → **Editar** em **Limitação** → por exemplo, taxa de 5 e rajada de 10 requisições por segundo.
3. **URL de invocação:** anote a URL, no formato `https://<api-id>.execute-api.us-east-1.amazonaws.com`. Ela aparece em **Detalhes** da API, ou em **Estágios** → `$default`. Você vai usá-la no `config.js` (seção 14).
4. **Permissão da função:** o console adiciona automaticamente à `arv-api` a permissão baseada em recurso para o API Gateway chamá-la. Confira em **Lambda** → `arv-api` → **Configuração** → **Permissões** que existe uma instrução com principal `apigateway.amazonaws.com`.

![Rotas da HTTP API integradas à função arv-api](<imagens/imagem (11).png>)

*Figura: Rotas da HTTP API integradas à função arv-api*

![Detalhes da API arv-api e do estágio $default](<imagens/imagem (21).png>)

*Figura: Detalhes da API arv-api e do estágio $default*

### Testar

Abra no navegador `https://<api-id>.execute-api.us-east-1.amazonaws.com/config`. A resposta esperada é um JSON como:

```json
{"maxBytes": 104857600, "maxDurationSeconds": 120, "uploadsEnabled": true, "faceSearchEnabled": false}
```

Se a resposta for `{"message":"Erro interno. Consulte os logs no CloudWatch."}`, veja os logs da função `arv-api` (seção 17). Se for `{"message":"Not Found"}`, confira se o caminho da rota está exatamente como na tabela da etapa 2.

---
## 14. Publicação do frontend

### 14.1 Ajustar `config.js`

1. Abra `frontend/config.js` no editor.
2. Troque o valor de `apiBaseUrl` pela URL de invocação do API Gateway, **sem barra final**:

```javascript
export const apiBaseUrl = 'https://abc123xyz.execute-api.us-east-1.amazonaws.com';
```

3. Os limites (`limits`) e parâmetros (`params`) são valores iniciais. O frontend consulta `GET /config` e usa os limites reais do backend.

O frontend não usa credenciais da AWS nem login. A única configuração do ambiente é `apiBaseUrl`.

### 14.2 Enviar os arquivos ao S3

1. **S3** → `arv-frontend-<ACCOUNT_ID>` → **Carregar**.
2. Envie, preservando a estrutura de pastas:
   - `index.html` e `config.js` na raiz do bucket;
   - as pastas `css/`, `js/` e `img/` (arrastar a pasta para o console mantém os caminhos).
3. **Não envie** `frontend/tests/`, `frontend/package.json`, `validacao*.txt` nem `.gitkeep`. São apenas de desenvolvimento.
4. **Carregar**.

Estrutura final do bucket:

```
index.html
config.js
css/styles.css
js/api.js, app.js, facesearch.js, gallery.js, geometry.js, library.js,
   overlay.js, player.js, portraits.js, spotlight.js, timeline.js, uploader.js
img/...
```


![Arquivos do frontend publicados no bucket arv-frontend](<imagens/imagem (16).png>)

*Figura: Arquivos do frontend publicados no bucket arv-frontend*

### 14.3 Atualizar o CloudFront

O CloudFront guarda arquivos em cache. Após qualquer reenvio (por exemplo, nova `apiBaseUrl`):

1. **CloudFront** → distribuição → **Invalidações** → **Criar invalidação**.
2. Caminho: `/*`. **Criar invalidação**.

### 14.4 Acessar

Abra `https://<DOMINIO_SITE>`. A página deve exibir o título "AI Movie Recognition", o subtítulo "Amazon Rekognition" e o botão "Enviar vídeo". Se o CloudFront retornar `AccessDenied`, revise a política do bucket (seção 5) e o ID da distribuição. Se o navegador mostrar erro de CORS no console, revise `CORS_ORIGIN` (seção 11.4) e o CORS do bucket de processamento (seção 6).

---


![Tela inicial do site publicado, antes de enviar ou abrir um vídeo](<imagens/imagem (22).png>)

*Figura: Tela inicial do site publicado, antes de enviar ou abrir um vídeo*

## 15. Interruptor de uploads (`uploadsEnabled`)

O interruptor é um item especial da tabela de status, sem necessidade de nova implantação.

| Atributo | Tipo | Valor |
|---|---|---|
| `videoId` (chave de partição) | String | `CONFIG` |
| `uploadsEnabled` | Booleano (BOOL) | `true` ou `false` |

### Criar o item

1. **DynamoDB** → tabela `arv-status` → **Explorar itens da tabela** → **Criar item**.
2. Alterne para a visualização **JSON** (opcional) e use:

```json
{
  "videoId": { "S": "CONFIG" },
  "uploadsEnabled": { "BOOL": true }
}
```

3. **Criar item**.

### Desabilitar e reabilitar

1. Abra o item `CONFIG` → altere `uploadsEnabled` para `false` (ou `true`) → **Salvar**.
2. O efeito é imediato, sem alterar as Lambdas.

### Comportamento

- **Desabilitado:** `POST /uploads` responde **HTTP 503** com mensagem em português ("Os envios de vídeo estão temporariamente desabilitados."). Se o arquivo já tiver chegado ao S3, a Validadora registra `REJECTED` com motivo `UPLOADS_DISABLED`, remove o objeto e **não chama o Rekognition**.
- **Item ausente ou sem o atributo `uploadsEnabled`:** os envios ficam **habilitados**. Por isso, crie o item e deixe-o explícito.
- O item `CONFIG` não aparece na Biblioteca (a API o ignora na listagem).

---

## 16. Verificação final

Execute uma verificação rápida de ponta a ponta com um MP4 H.264 curto (por exemplo, 10 a 20 segundos):

1. Abra o frontend e clique em **Enviar vídeo**. A barra de progresso deve chegar a 100%.
2. No S3, o arquivo aparece em `uploads/{videoId}.mp4`.
3. No DynamoDB, o item do vídeo passa por `VALIDATING` → `ANALYZING` e, depois da conclusão do Rekognition, por `PROCESSING_RESULTS` → `COMPLETED`.
4. No S3, aparece `results/{videoId}.json`.
5. Na Biblioteca, o vídeo fica `COMPLETED`. Ao selecioná-lo, o Player exibe as marcações verdes e vermelhas.

> **Prepare um vídeo de teste que passe na validação:** MP4 com codec H.264, até 120 s e até 100 MiB. Vídeos baixados da internet costumam usar VP9 ou AV1 e são rejeitados com `CODEC_NOT_H264`. Para gerar um vídeo de teste de 20 s com o `ffmpeg`:
>
> ```powershell
> ffmpeg -i entrada.mp4 -t 20 -c:v libx264 -pix_fmt yuv420p -c:a aac -movflags +faststart teste-h264.mp4
> ```
>
> Envie o arquivo **uma única vez**. Cada vídeo aprovado gera uma análise paga no Rekognition. Envios que falham antes de chegar ao S3 não geram análise.
Os testes completos, com resultados esperados, estão no `TESTES.md`.

## 17. Solução de problemas

| Sintoma | Causa provável | Como corrigir e validar |
|---|---|---|
| `Runtime.ImportModuleError: No module named 'common'` | `common/` não está na raiz do zip, ou o zip foi gerado com `Compress-Archive` | Gere novamente com `tar` (seção 11.2), reenvie e confira com `tar -tf`. |
| `Unable to import module 'validator.handler'` | Handler incorreto | Use `validator.handler.lambda_handler` (e os equivalentes da seção 11.1). |
| Upload termina, mas nada acontece no DynamoDB | Sem permissão do S3 na Lambda ou notificação ausente | Revise as seções 12.2 e 12.3. Em **CloudWatch** → **Log groups** → `/aws/lambda/arv-validadora`, procure invocações. |
| Console recusa criar a notificação do S3 ("Unable to validate the following destination configurations") | Falta a permissão baseada em recurso da Lambda | Faça a seção 12.2 antes da 12.3. |
| Status fica em `ANALYZING` | O SNS não chegou à Lambda_Resultados | Confira a assinatura (seção 12.1), a permissão do SNS na Lambda e a política do tópico (seção 9.2). |
| `FAILED` com `AccessDeniedException` ou `InvalidParameterException` ao iniciar | `REKOGNITION_ROLE_ARN` ou `SNS_TOPIC_ARN` incorretos, `iam:PassRole` ausente, ou nome do tópico sem prefixo `AmazonRekognition` | Revise as seções 8, 9 e 10. |
| `FAILED` com `InvalidS3ObjectException` | O Rekognition não consegue ler o vídeo | O papel da Validadora precisa de `s3:GetObject` em `uploads/*` e o bucket deve estar em `us-east-1`. |
| `REJECTED` com `UPLOADS_DISABLED` | Interruptor desligado | Ajuste `uploadsEnabled` (seção 15). |
| "Não foi possível enviar o vídeo", e na aba Network o preflight para o bucket `arv-processamento-...` retorna 403 com "CORS error" | O CORS do bucket de processamento (aplicado automaticamente pelo console) não inclui o endereço do site, ou não permite `POST` | Edite **S3** → bucket de processamento → **Permissões** → **CORS** e use a regra da seção 6, com a origem exatamente igual ao endereço do site. Recarregue com Ctrl+F5. |
| "O envio foi recusado pelo armazenamento", e na aba Network o `POST` ao bucket `arv-processamento-...` retorna 403 | O S3 recusou o POST pré-assinado. A causa mais comum é a `arv-api-role` sem `s3:PutObject` no recurso `arn:aws:s3:::arv-processamento-<ACCOUNT_ID>/uploads/*`, porque o POST é assinado com as credenciais do papel | Clique no `POST` com 403 → aba **Response** e leia `<Code>` e `<Message>` do XML. Corrija o `Resource` da declaração `S3GravarUploadsPorPostPreAssinado` no IAM. Valide no simulador de políticas do IAM (`s3:PutObject` em `uploads/teste.mp4`) antes de reenviar. |
| Vídeo aparece como **Rejeitado** na Biblioteca | A `arv-validadora` rejeitou o arquivo. Motivos: `FILE_TOO_LARGE` (acima de 100 MiB), `NOT_MP4` (formato inválido ou MP4 fragmentado), `CODEC_NOT_H264` (codec diferente de H.264, comum em vídeos baixados da internet) e `DURATION_EXCEEDED` (acima de 120 s) | Leia o atributo `reason` do item no DynamoDB, ou a linha `rejected` no log de `/aws/lambda/arv-validadora`. Converta o vídeo (veja a seção 16) e envie de novo. O Rekognition não é chamado em vídeos rejeitados. |
| Mensagem "Recurso não encontrado." logo após o envio | A tela consultou `GET /videos/{id}` antes de a validadora gravar o item no DynamoDB | Inofensivo. Aguarde alguns segundos e recarregue a Biblioteca. |
| Erro de CORS no navegador | `CORS_ORIGIN` ou CORS do bucket divergentes do domínio do CloudFront | Use exatamente `https://<DOMINIO_SITE>`, sem barra final, e confirme que o API Gateway não tem CORS próprio. |
| `/videos/{id}` retorna 500 com status `COMPLETED` | `results/{videoId}.json` ausente | Verifique o objeto no S3 e os logs da Lambda_Resultados. |

Para ver logs: **CloudWatch** → **Log groups** → `/aws/lambda/<nome-da-função>`. As linhas são JSON e trazem o `videoId`, o que permite filtrar por vídeo. Configure uma retenção (por exemplo, 14 dias) em cada grupo para limitar custos.

## 18. Evolução opcional: pesquisa facial em coleção

Esta etapa é opcional. Pule-a se quiser apenas o fluxo nativo. Com `FACE_SEARCH_ENABLED` ausente, nada muda e as rotas novas respondem `403`.

> **Custo:** cada pesquisa facial é uma terceira análise paga por minuto de vídeo (além de celebridades e rostos). O `IndexFaces` é cobrado por imagem e a coleção cobra armazenamento por vetor facial. Confira os preços atuais do Amazon Rekognition.

1. **Permissões.** Confirme que o papel da API usa o `iam/api-role-policy.json` atual (statements `RekognitionColecaoPersonalizadaOpcional`, `PassRoleDoServicoRekognitionParaNotificacaoSns` e `DynamoDBRegistrarJobDePesquisaFacial`, com `<ID_COLECAO>` substituído) e que o papel da Resultados usa o `iam/results-role-policy.json` atual (inclui `rekognition:GetFaceSearch`).
2. **Variáveis da API** (Lambda → Configuração → Variáveis de ambiente):
   - `FACE_SEARCH_ENABLED` = `true`
   - `COLLECTION_ID` = o mesmo `<ID_COLECAO>` da política (padrão `amazon-rekognition-video-faces`)
   - `SNS_TOPIC_ARN` = ARN do tópico da etapa 8
   - `REKOGNITION_ROLE_ARN` = ARN do papel da etapa 9
   
   Opcional: `COLLECTION_ID` também na Lambda_Resultados, para gravar o mesmo ID no JSON.
3. **Rotas no API Gateway.** Crie, apontando para a integração da Lambda de API:

| Método | Caminho |
|---|---|
| `POST` | `/collection` |
| `POST` | `/collection/index` |
| `POST` | `/videos/{videoId}/facesearch` |

4. **Retratos.** Envie imagens autorizadas para `portraits/{celebrityId}.jpg` (também `jpeg` ou `png`). O `celebrityId` deve ter só letras, números, `_` ou `-` (até 64 caracteres) e corresponder ao identificador usado nos resultados.
5. **Criar e indexar a coleção** (a API não exige login, então use `curl.exe` com cuidado e só a partir de um ambiente seu):

```powershell
curl.exe -s -X POST "<API_URL>/collection"
curl.exe -s -X POST "<API_URL>/collection/index"
```

   - **O que faz:** o primeiro cria a coleção (idempotente). O segundo indexa as imagens de `portraits/`.
   - **Resultado esperado:** `{"collectionId": "...", "created": true}` e, depois, listas `indexed`, `skipped` e `failed`. Repetir o segundo comando move os itens para `skipped`.
6. **Iniciar a pesquisa em um vídeo `COMPLETED`:**

```powershell
curl.exe -s -X POST "<API_URL>/videos/<videoId>/facesearch"
```

   - **Resultado esperado:** `202` com `jobId` e `faceSearchStatus: IN_PROGRESS`. Ao terminar, o DynamoDB mostra `faceSearchStatus = COMPLETED` e existe `results/<videoId>.facesearch.json` no S3.
7. **Frontend.** Reenvie `js/facesearch.js`, `js/app.js` e `index.html`, `css/styles.css` (seção 14) e invalide o cache do CloudFront. O alternador **Nativo | Coleção** aparece quando `GET /config` traz `faceSearchEnabled: true`.
8. **Desligar:** remova `FACE_SEARCH_ENABLED` (ou deixe vazio). Para apagar a coleção e parar a cobrança de armazenamento, use `aws rekognition delete-collection --collection-id <ID_COLECAO> --region us-east-1`.

---

## 19. Limpeza

Para remover o ambiente, exclua manualmente, nesta ordem: API Gateway, Lambdas (e seus grupos de logs), assinatura e tópico SNS, distribuição CloudFront (desabilite e aguarde antes de excluir), buckets S3 (esvazie antes), tabela DynamoDB e, por fim, os papéis IAM. Nada é criado fora dos passos acima.
