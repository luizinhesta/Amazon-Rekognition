# Implantação manual pelo console da AWS

Este guia descreve, passo a passo, como implantar a aplicação **AI Movie Recognition – Amazon Rekognition** usando somente o **Console de Gerenciamento da AWS**. Não existe CloudFormation, Terraform, CDK nem script que crie recursos na conta. Tudo é criado por você, na ordem abaixo.

- **Região:** `us-east-1` (N. da Virgínia). Use a mesma região em todos os serviços.
- **Runtime das Lambdas:** Python 3.12, arquitetura `x86_64`.
- **Sem dependências de terceiros:** as Lambdas usam apenas o `boto3` que já vem no runtime. Não há layers.
- **Operações do Rekognition Video usadas:** `StartCelebrityRecognition`, `GetCelebrityRecognition`, `StartFaceDetection` e `GetFaceDetection`.

> Os custos do Rekognition Video são cobrados por minuto de vídeo analisado, e cada vídeo gera duas análises (celebridades e rostos). Mantenha o limite de duração baixo e use o interruptor de uploads (seção 12) para bloquear novos envios quando não estiver testando.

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

| Item | Exemplo de nome | Placeholder nos JSONs de `iam/` |
|---|---|---|
| ID da conta AWS | `123456789012` | `<ACCOUNT_ID>` |
| Região | `us-east-1` | `<REGIAO>` |
| Bucket do frontend | `arv-frontend-123456789012` | `<BUCKET_FRONTEND>` |
| Bucket de processamento | `arv-processamento-123456789012` | `<BUCKET_PROCESSAMENTO>` |
| Tabela DynamoDB | `arv-status` | `<TABELA_STATUS>` |
| Tópico SNS (o nome **deve** começar com `AmazonRekognition`) | `AmazonRekognition-arv-conclusao` | `AmazonRekognition-<NOME_TOPICO>` (use `<NOME_TOPICO>` = `arv-conclusao`) |
| Papel de serviço do Rekognition | `arv-rekognition-sns-role` | `<NOME_PAPEL_REKOGNITION>` |
| Função API | `arv-api` | `<NOME_FUNCAO_API>` |
| Função Validadora | `arv-validadora` | `<NOME_FUNCAO_VALIDADORA>` |
| Função Resultados | `arv-resultados` | `<NOME_FUNCAO_RESULTADOS>` |
| Domínio do CloudFront (gerado na etapa 5) | `d111111abcdef8.cloudfront.net` | `<DOMINIO_CLOUDFRONT>` |
| ID da distribuição (gerado na etapa 5) | `E1ABCDEF123456` | `<ID_DISTRIBUICAO_CLOUDFRONT>` |

**Como usar os JSONs de `iam/`:** abra cada arquivo no editor, copie o conteúdo, substitua **todos** os placeholders `<...>` pelos valores acima e cole no console. Não grave os valores reais de volta no repositório.

---

## 3. Bucket S3 do frontend

1. Console → **S3** → **Criar bucket**.
2. **Nome:** o valor de `<BUCKET_FRONTEND>`. **Região:** `us-east-1`.
3. **Propriedade de objetos:** ACLs desabilitadas (recomendado).
4. **Bloquear todo o acesso público:** mantenha **marcado** (Block Public Access habilitado, Requisito 6.1).
5. Criptografia padrão SSE-S3 e versionamento desabilitado (padrões).
6. **Criar bucket**. Ainda não aplique a política de bucket: ela depende do ID da distribuição (etapa 5).

## 4. Bucket S3 de processamento

1. **Criar bucket** com o nome `<BUCKET_PROCESSAMENTO>`, região `us-east-1`.
2. Mantenha **Block Public Access totalmente habilitado** (Requisito 6.2).
3. Após criar, abra o bucket e crie três pastas: `uploads/`, `results/` e `portraits/`.
   - `portraits/` é opcional. Se quiser fotos oficiais dos atores, envie arquivos `portraits/{celebrityId}.jpg` de imagens que você tenha direito de usar. Sem elas, o frontend recorta o rosto do próprio vídeo.
4. Opcional, recomendado para custo: aba **Gerenciamento** → **Criar regra de ciclo de vida** que expira objetos do prefixo `uploads/` após 1 ou 7 dias.
5. **Não** configure CORS nem notificações agora. Isso é feito nas etapas 6 e 12.

## 5. CloudFront com Origin Access Control (OAC)

1. Console → **CloudFront** → **Criar distribuição**.
2. **Origin domain:** escolha o bucket `<BUCKET_FRONTEND>` (endpoint S3, não o endpoint de site estático).
3. **Acesso à origem:** **Origin access control settings (recommended)** → **Criar nova configuração OAC** → tipo **S3**, assinatura **Sign requests**. Salve.
4. **Viewer protocol policy:** **Redirect HTTP to HTTPS**.
5. **Allowed HTTP methods:** `GET, HEAD`.
6. **Cache policy:** `CachingOptimized` (padrão recomendado).
7. **Default root object:** `index.html`.
8. **WAF:** desabilitado (uso pessoal). **Price class:** escolha a mais barata que atenda você.
9. **Criar distribuição**. Ao final da criação, o console exibe um aviso e um botão **Copy policy**: copie a política sugerida.
10. Anote o **domínio** (`dxxxx.cloudfront.net`) e o **ID da distribuição**.

### Política do bucket do frontend

1. Vá em **S3** → bucket `<BUCKET_FRONTEND>` → **Permissões** → **Política do bucket** → **Editar**.
2. Cole o conteúdo de `iam/frontend-bucket-policy.json` com `<BUCKET_FRONTEND>`, `<ACCOUNT_ID>` e `<ID_DISTRIBUICAO_CLOUDFRONT>` substituídos. Ela é equivalente à política sugerida pelo console: só o CloudFront dessa distribuição pode ler objetos (`s3:GetObject`).
3. Salve. Confirme que o Block Public Access continua habilitado.

> O acesso aos vídeos e resultados **não** passa pelo CloudFront. O navegador usa URLs pré-assinadas do bucket de processamento, geradas pela API.

## 6. CORS do bucket de processamento

O CORS permite que o navegador, a partir do domínio do CloudFront, envie (`POST`) e leia (`GET`) objetos do bucket (Requisito 6.5).

1. **S3** → `<BUCKET_PROCESSAMENTO>` → **Permissões** → **CORS (Cross-origin resource sharing)** → **Editar**.
2. Abra `iam/processing-bucket-cors.json`, substitua `<DOMINIO_CLOUDFRONT>` (sem barra final, com `https://`).
3. O editor do console espera **somente a lista de regras**. Cole o conteúdo do array `CORSRules`, ou seja, o trecho que começa em `[` (colchete) e termina em `]`:

```json
[
  {
    "AllowedOrigins": ["https://<DOMINIO_CLOUDFRONT>"],
    "AllowedMethods": ["GET", "POST"],
    "AllowedHeaders": ["*"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3000
  }
]
```

4. Salve. A origem precisa ser exatamente a do CloudFront, sem outras origens nem `*`.

## 7. Tabela DynamoDB e item `CONFIG`

1. Console → **DynamoDB** → **Tabelas** → **Criar tabela**.
2. **Nome:** `<TABELA_STATUS>`. **Chave de partição:** `videoId` (tipo **String**). Sem chave de classificação.
3. **Configurações da tabela:** **Personalizar configurações** → **Modo de capacidade:** **Sob demanda**.
4. Mantenha a criptografia padrão. Não crie índices secundários (a Biblioteca usa `Scan`, adequado ao volume pessoal).
5. **Criar tabela**.
6. Crie o item de configuração (veja a seção 15 para detalhes): **Explorar itens da tabela** → **Criar item** → `videoId` = `CONFIG` e `uploadsEnabled` (Booleano) = `true`.

Anote o ARN da tabela, se quiser conferir as políticas depois.

## 8. Tópico SNS

1. Console → **SNS** → **Tópicos** → **Criar tópico**.
2. **Tipo:** Padrão. **Nome:** `AmazonRekognition-arv-conclusao` (o prefixo `AmazonRekognition` é obrigatório para o papel de serviço do Rekognition funcionar).
3. **Criar tópico** e anote o ARN, no formato `arn:aws:sns:us-east-1:<ACCOUNT_ID>:AmazonRekognition-arv-conclusao`.
4. A política de acesso do tópico será editada na etapa 9, depois de o papel existir.

## 9. Papel de serviço do Rekognition e política do tópico

O Rekognition Video não publica no SNS com as credenciais da Lambda. Ele assume um papel próprio, informado em `NotificationChannel.RoleArn`.

### 9.1 Criar o papel

1. Console → **IAM** → **Funções** → **Criar função**.
2. **Tipo de entidade confiável:** **Política de confiança personalizada**. Cole `iam/rekognition-service-role-trust.json` (com `<ACCOUNT_ID>` substituído). Ele permite que `rekognition.amazonaws.com` assuma o papel, limitado à sua conta.
3. **Avançar** sem anexar políticas gerenciadas. **Nome da função:** `<NOME_PAPEL_REKOGNITION>`. **Criar função**.
4. Abra a função → **Adicionar permissões** → **Criar política em linha** → aba **JSON** → cole `iam/rekognition-service-role-policy.json` (com região, conta e nome do tópico substituídos). Nome sugerido: `publicar-no-topico-sns`.
5. Anote o ARN do papel: `arn:aws:iam::<ACCOUNT_ID>:role/<NOME_PAPEL_REKOGNITION>`.

### 9.2 Política de acesso do tópico SNS

1. **SNS** → tópico → **Editar** → **Política de acesso**.
2. Substitua o conteúdo por `iam/sns-topic-access-policy.json` (com placeholders substituídos). Ele permite `sns:Publish` somente ao papel do Rekognition e nega publicações sem TLS.
3. Salve.

> A entrega do SNS para a Lambda não depende desta política. Ela depende da permissão baseada em recurso da Lambda (seção 12.1).

## 10. Papéis IAM das três Lambdas

As funções usam papéis **distintos**, com permissões mínimas por ARN e prefixo (Requisito 11.2). Repita o procedimento três vezes:

| Papel (sugestão) | Política em linha (arquivo) | Para a função |
|---|---|---|
| `arv-api-role` | `iam/api-role-policy.json` | `<NOME_FUNCAO_API>` |
| `arv-validadora-role` | `iam/validator-role-policy.json` | `<NOME_FUNCAO_VALIDADORA>` |
| `arv-resultados-role` | `iam/results-role-policy.json` | `<NOME_FUNCAO_RESULTADOS>` |

Para cada papel:

1. **IAM** → **Funções** → **Criar função** → **Política de confiança personalizada**.
2. Cole `iam/lambda-trust-policy.json` (substitua `<ACCOUNT_ID>`). Ele permite que `lambda.amazonaws.com` assuma o papel.
3. **Avançar** sem políticas gerenciadas. Informe o nome do papel e crie.
4. Abra o papel → **Adicionar permissões** → **Criar política em linha** → **JSON** → cole o arquivo correspondente da tabela, com todos os placeholders substituídos.
5. Salve a política.

Resumo do que cada papel pode fazer:

- **API:** `s3:PutObject` em `uploads/*` (necessário porque o POST pré-assinado é assinado com as credenciais do papel), `s3:GetObject` em `uploads/*`, `results/*`, `portraits/*`, `s3:ListBucket` limitado a esses prefixos (para distinguir objeto inexistente), `dynamodb:GetItem` e `dynamodb:Scan` na tabela e logs da própria função.
- **Validadora:** `s3:GetObject` e `s3:DeleteObject` em `uploads/*`, `dynamodb:GetItem/PutItem/UpdateItem`, `rekognition:StartCelebrityRecognition` e `rekognition:StartFaceDetection`, `iam:PassRole` **apenas** para o papel do Rekognition (condição `iam:PassedToService = rekognition.amazonaws.com`) e logs da própria função. O Rekognition lê o vídeo no S3 com as permissões de `GetObject` do chamador, por isso esse acesso é necessário.
- **Resultados:** `s3:PutObject` em `results/*`, `dynamodb:GetItem/UpdateItem`, `rekognition:GetCelebrityRecognition` e `rekognition:GetFaceDetection` e logs da própria função.

> Os grupos de logs `/aws/lambda/<nome-da-função>` são criados automaticamente na primeira execução (as políticas incluem `logs:CreateLogGroup`).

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
| `<NOME_FUNCAO_API>` | `common/` e `api/` | `api.handler.lambda_handler` |
| `<NOME_FUNCAO_VALIDADORA>` | `common/` e `validator/` | `validator.handler.lambda_handler` |
| `<NOME_FUNCAO_RESULTADOS>` | `common/` e `results/` | `results.handler.lambda_handler` |

### 11.2 Gerar os zips (Windows)

Execute no PowerShell, **dentro da pasta `backend/`** do repositório. O comando `tar` do Windows 10/11 gera um zip com separadores `/`, aceitos pelo Lambda, e `--exclude` evita incluir `__pycache__`. Os arquivos são gravados na pasta temporária do usuário, fora do repositório:

```powershell
tar -a -c -f "$env:TEMP\arv-api.zip"        --exclude=__pycache__ --exclude=.gitkeep common api
tar -a -c -f "$env:TEMP\arv-validadora.zip" --exclude=__pycache__ --exclude=.gitkeep common validator
tar -a -c -f "$env:TEMP\arv-resultados.zip" --exclude=__pycache__ --exclude=.gitkeep common results
```

Cada comando cria um `.zip` com as pastas indicadas na raiz. Para conferir o conteúdo:

```powershell
tar -tf "$env:TEMP\arv-validadora.zip"
```

O resultado esperado são entradas começando por `common/` e `validator/`, sem prefixo `backend/`.

> Evite `Compress-Archive` no Windows PowerShell 5.1: ele grava caminhos com barra invertida, e o Lambda não encontra os módulos (`No module named 'common'`).

### 11.3 Criar cada função

Para cada uma das três funções:

1. Console → **Lambda** → **Criar função** → **Criar do zero**.
2. **Nome:** conforme a tabela da seção 2. **Runtime:** Python 3.12. **Arquitetura:** x86_64.
3. **Permissões** → **Alterar a função de execução padrão** → **Usar uma função existente** → escolha o papel correspondente (seção 10).
4. **Criar função**.
5. Aba **Código** → **Fazer upload de** → **Arquivo .zip** → selecione o zip correspondente.
6. **Configurações de runtime** → **Editar** → **Manipulador (Handler):** valor da tabela da seção 11.1.
7. **Configuração** → **Configuração geral** → **Editar**: memória e tempo limite conforme a tabela abaixo.
8. **Configuração** → **Variáveis de ambiente** → **Editar**: cadastre as variáveis da seção 11.4.

| Função | Memória | Timeout |
|---|---|---|
| API | 256 MB | 15 s |
| Validadora | 256 MB | 60 s (lê trechos do MP4 pelo S3) |
| Resultados | 512 MB | 5 min (coleta paginada e correlação) |

### 11.4 Variáveis de ambiente por função

Os nomes e valores padrão vêm de `backend/common/config.py`. Variáveis ausentes ou inválidas usam o padrão da coluna "Padrão". Os nomes de variável são sensíveis a maiúsculas.

**API (`<NOME_FUNCAO_API>`)**

| Variável | Obrigatória | Valor | Padrão |
|---|---|---|---|
| `BUCKET_PROC` | Sim | Nome do bucket de processamento | (vazio) |
| `TABLE_NAME` | Sim | Nome da tabela DynamoDB | (vazio) |
| `CORS_ORIGIN` | Sim | `https://<DOMINIO_CLOUDFRONT>` (sem barra final) | (vazio: sem cabeçalho CORS) |
| `MAX_FILE_BYTES` | Não | Tamanho máximo do upload em bytes | `104857600` (100 MiB) |
| `MAX_DURATION_SECONDS` | Não | Duração máxima informada em `GET /config` | `120` |
| `URL_EXPIRES` | Não | Validade das URLs GET em segundos (máximo `3600`) | `3600` |
| `FACE_SEARCH_ENABLED` | Não | `true` liga a pesquisa facial em coleção (seção 18) | desligado |
| `COLLECTION_ID` | Não | ID da coleção do Rekognition (seção 18) | `amazon-rekognition-video-faces` |
| `SNS_TOPIC_ARN` | Só com pesquisa facial | ARN do tópico `AmazonRekognition-...` | (vazio) |
| `REKOGNITION_ROLE_ARN` | Só com pesquisa facial | ARN do papel `<NOME_PAPEL_REKOGNITION>` | (vazio) |

**Validadora (`<NOME_FUNCAO_VALIDADORA>`)**

| Variável | Obrigatória | Valor | Padrão |
|---|---|---|---|
| `BUCKET_PROC` | Sim | Nome do bucket de processamento | (vazio) |
| `TABLE_NAME` | Sim | Nome da tabela DynamoDB | (vazio) |
| `SNS_TOPIC_ARN` | Sim | ARN do tópico `AmazonRekognition-...` | (vazio) |
| `REKOGNITION_ROLE_ARN` | Sim | ARN do papel `<NOME_PAPEL_REKOGNITION>` | (vazio) |
| `MAX_FILE_BYTES` | Não | Mesmo valor da API | `104857600` |
| `MAX_DURATION_SECONDS` | Não | Duração máxima em segundos | `120` |

**Resultados (`<NOME_FUNCAO_RESULTADOS>`)**

| Variável | Obrigatória | Valor | Padrão |
|---|---|---|---|
| `BUCKET_PROC` | Sim | Nome do bucket de processamento | (vazio) |
| `TABLE_NAME` | Sim | Nome da tabela DynamoDB | (vazio) |
| `TOLERANCE_MS` | Não | Tolerância temporal da correlação (ms) | `500` |
| `MIN_CONFIDENCE` | Não | Confiança mínima de celebridade (0 a 100) | `90` |
| `MIN_IOU` | Não | IoU mínimo da associação | `0.3` |

> Mantenha `MAX_FILE_BYTES` igual na API e na Validadora. A API recusa o upload no limite que ela conhece e inclui esse limite no POST pré-assinado (`content-length-range`). A Validadora confere o tamanho real do objeto. O `config.js` do frontend traz limites iniciais diferentes, mas o `app.js` os substitui pelos valores de `GET /config`.

---

## 12. Permissões baseadas em recurso e gatilhos

Tanto o SNS quanto o S3 são **serviços externos** que precisam de autorização para invocar uma Lambda. Essa autorização fica na **política baseada em recurso da própria função** (aba **Permissões**), e não nos papéis IAM. Sem ela, o gatilho falha em silêncio ou o console recusa a configuração.

### 12.1 SNS invocando a Lambda_Resultados

1. **Lambda** → `<NOME_FUNCAO_RESULTADOS>` → **Configuração** → **Permissões** → **Instruções de política baseada em recursos** → **Adicionar permissões**.
2. Escolha **Serviço da AWS** e preencha:
   - **Serviço:** SNS.
   - **ID da instrução:** `permitir-sns-topico-rekognition`.
   - **ARN de origem (Principal/Source ARN):** ARN do tópico `AmazonRekognition-arv-conclusao`.
   - **Ação:** `lambda:InvokeFunction`.
3. Salve. A instrução equivale a:

```json
{
  "Sid": "permitir-sns-topico-rekognition",
  "Effect": "Allow",
  "Principal": { "Service": "sns.amazonaws.com" },
  "Action": "lambda:InvokeFunction",
  "Resource": "arn:aws:lambda:<REGIAO>:<ACCOUNT_ID>:function:<NOME_FUNCAO_RESULTADOS>",
  "Condition": {
    "ArnLike": { "AWS:SourceArn": "arn:aws:sns:<REGIAO>:<ACCOUNT_ID>:AmazonRekognition-<NOME_TOPICO>" }
  }
}
```

4. Crie a assinatura: **SNS** → tópico → **Criar assinatura** → **Protocolo:** AWS Lambda → **Endpoint:** ARN da `<NOME_FUNCAO_RESULTADOS>` → **Criar assinatura**. O status deve ficar **Confirmada** (para Lambda não há e-mail de confirmação).

> Se preferir, em **Lambda** → **Adicionar gatilho** → **SNS**, o console cria a assinatura e a permissão ao mesmo tempo. Confira depois, na política baseada em recurso, se a instrução existe.

### 12.2 S3 invocando a Lambda_Validadora

Esta permissão precisa existir **antes** da notificação de eventos do bucket, senão o console recusa a configuração.

1. **Lambda** → `<NOME_FUNCAO_VALIDADORA>` → **Configuração** → **Permissões** → **Instruções de política baseada em recursos** → **Adicionar permissões** → **Serviço da AWS**:
   - **Serviço:** S3.
   - **ID da instrução:** `permitir-s3-bucket-processamento`.
   - **ARN de origem:** `arn:aws:s3:::<BUCKET_PROCESSAMENTO>`.
   - **ID da conta de origem:** `<ACCOUNT_ID>` (evita que outro bucket com o mesmo nome invoque a função).
   - **Ação:** `lambda:InvokeFunction`.
2. Salve. A instrução equivale a:

```json
{
  "Sid": "permitir-s3-bucket-processamento",
  "Effect": "Allow",
  "Principal": { "Service": "s3.amazonaws.com" },
  "Action": "lambda:InvokeFunction",
  "Resource": "arn:aws:lambda:<REGIAO>:<ACCOUNT_ID>:function:<NOME_FUNCAO_VALIDADORA>",
  "Condition": {
    "StringEquals": { "AWS:SourceAccount": "<ACCOUNT_ID>" },
    "ArnLike": { "AWS:SourceArn": "arn:aws:s3:::<BUCKET_PROCESSAMENTO>" }
  }
}
```

### 12.3 Notificação de eventos do bucket de processamento

A notificação vale **somente** para o prefixo `uploads/` e o sufixo `.mp4` (Requisito 6.7). Isso evita que gravações em `results/` e `portraits/` disparem a Validadora.

1. **S3** → `<BUCKET_PROCESSAMENTO>` → **Propriedades** → **Notificações de eventos** → **Criar notificação de evento**.
2. **Nome do evento:** `UploadsMp4ParaLambdaValidadora`.
3. **Prefixo:** `uploads/`. **Sufixo:** `.mp4`.
4. **Tipos de evento:** **Todos os eventos de criação de objeto** (`s3:ObjectCreated:*`).
5. **Destino:** **Função do Lambda** → escolha `<NOME_FUNCAO_VALIDADORA>`.
6. Salve.

`iam/processing-bucket-notification.json` mostra a configuração equivalente (referência). O console cria o mesmo resultado pelos campos acima.

> Atenção: a Validadora apaga os objetos rejeitados do prefixo `uploads/`. Esse evento é de remoção e não de criação, portanto não gera nova invocação. Nunca configure a notificação para o prefixo `results/`.

---

## 13. API Gateway (HTTP API)

1. Console → **API Gateway** → **Criar API** → **HTTP API** → **Construir**.
2. **Integrações** → **Adicionar integração** → **Lambda** → região `us-east-1` → função `<NOME_FUNCAO_API>`. **Versão do payload:** 2.0 (padrão).
3. **Nome da API:** `arv-api`. **Avançar**.
4. **Configurar rotas.** Remova a rota padrão sugerida e crie, todas apontando para a integração da Lambda de API:

| Método | Caminho |
|---|---|
| `POST` | `/uploads` |
| `GET` | `/videos` |
| `GET` | `/videos/{videoId}` |
| `GET` | `/config` |
| `OPTIONS` | `/{proxy+}` |

   A rota `OPTIONS` envia as requisições de pré-verificação do navegador (preflight) para a Lambda, que responde com os cabeçalhos CORS.

5. **Estágios:** mantenha `$default` com **implantação automática** habilitada. **Criar**.
6. **CORS:** **não configure** CORS no API Gateway (menu **CORS** da API). A Lambda já envia `Access-Control-Allow-Origin` com o valor de `CORS_ORIGIN`, restrito ao CloudFront (Requisito 6.6). Se o API Gateway tiver CORS próprio, ele sobrescreve esse comportamento.
7. Recomendado para controle de custo e abuso: **Estágios** → `$default` → **Editar** em **Limitação (throttling)** → por exemplo, limite de taxa de 5 e rajada de 10 requisições por segundo.
8. Anote a **URL de invocação**, no formato `https://<api-id>.execute-api.us-east-1.amazonaws.com`.

O console adiciona automaticamente à Lambda de API a permissão baseada em recurso para o API Gateway invocá-la. Confira em **Lambda** → `<NOME_FUNCAO_API>` → **Permissões** que há uma instrução com principal `apigateway.amazonaws.com`.

Teste rápido no navegador: abra `https://<api-id>.execute-api.us-east-1.amazonaws.com/config`. A resposta esperada é um JSON como:

```json
{"maxBytes": 104857600, "maxDurationSeconds": 120, "uploadsEnabled": true}
```

Se a resposta for `{"message":"Erro interno. Consulte os logs no CloudWatch."}`, veja os logs da função (seção 17).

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

1. **S3** → `<BUCKET_FRONTEND>` → **Carregar**.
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

### 14.3 Atualizar o CloudFront

O CloudFront guarda arquivos em cache. Após qualquer reenvio (por exemplo, nova `apiBaseUrl`):

1. **CloudFront** → distribuição → **Invalidações** → **Criar invalidação**.
2. Caminho: `/*`. **Criar invalidação**.

### 14.4 Acessar

Abra `https://<DOMINIO_CLOUDFRONT>`. A página deve exibir o título "AI Movie Recognition", o subtítulo "Amazon Rekognition" e o botão "Enviar vídeo". Se o CloudFront retornar `AccessDenied`, revise a política do bucket (seção 5) e o ID da distribuição. Se o navegador mostrar erro de CORS no console, revise `CORS_ORIGIN` (seção 11.4) e o CORS do bucket de processamento (seção 6).

---

## 15. Interruptor de uploads (`uploadsEnabled`)

O interruptor é um item especial da tabela de status, sem necessidade de nova implantação.

| Atributo | Tipo | Valor |
|---|---|---|
| `videoId` (chave de partição) | String | `CONFIG` |
| `uploadsEnabled` | Booleano (BOOL) | `true` ou `false` |

### Criar o item

1. **DynamoDB** → tabela `<TABELA_STATUS>` → **Explorar itens da tabela** → **Criar item**.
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

Os testes completos, com resultados esperados, estão no `TESTES.md`.

## 17. Solução de problemas

| Sintoma | Causa provável | Como corrigir e validar |
|---|---|---|
| `Runtime.ImportModuleError: No module named 'common'` | `common/` não está na raiz do zip, ou o zip foi gerado com `Compress-Archive` | Gere novamente com `tar` (seção 11.2), reenvie e confira com `tar -tf`. |
| `Unable to import module 'validator.handler'` | Handler incorreto | Use `validator.handler.lambda_handler` (e os equivalentes da seção 11.1). |
| Upload termina, mas nada acontece no DynamoDB | Sem permissão do S3 na Lambda ou notificação ausente | Revise as seções 12.2 e 12.3. Em **CloudWatch** → **Log groups** → `/aws/lambda/<NOME_FUNCAO_VALIDADORA>`, procure invocações. |
| Console recusa criar a notificação do S3 ("Unable to validate the following destination configurations") | Falta a permissão baseada em recurso da Lambda | Faça a seção 12.2 antes da 12.3. |
| Status fica em `ANALYZING` | O SNS não chegou à Lambda_Resultados | Confira a assinatura (seção 12.1), a permissão do SNS na Lambda e a política do tópico (seção 9.2). |
| `FAILED` com `AccessDeniedException` ou `InvalidParameterException` ao iniciar | `REKOGNITION_ROLE_ARN` ou `SNS_TOPIC_ARN` incorretos, `iam:PassRole` ausente, ou nome do tópico sem prefixo `AmazonRekognition` | Revise as seções 8, 9 e 10. |
| `FAILED` com `InvalidS3ObjectException` | O Rekognition não consegue ler o vídeo | O papel da Validadora precisa de `s3:GetObject` em `uploads/*` e o bucket deve estar em `us-east-1`. |
| `REJECTED` com `UPLOADS_DISABLED` | Interruptor desligado | Ajuste `uploadsEnabled` (seção 15). |
| Erro de CORS no navegador | `CORS_ORIGIN` ou CORS do bucket divergentes do domínio do CloudFront | Use exatamente `https://<DOMINIO_CLOUDFRONT>`, sem barra final, e confirme que o API Gateway não tem CORS próprio. |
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
