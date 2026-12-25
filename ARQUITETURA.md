# Arquitetura

Este documento descreve a arquitetura AWS do **Amazon-Rekognition-Video** ("AI Movie Recognition – Amazon Rekognition"): os componentes, o que cada um faz, os fluxos de upload, processamento e reprodução, as integrações, a segurança e as permissões IAM. Para implantar, consulte o `IMPLANTACAO.md`. Para validar, consulte o `TESTES.md`.

A região é **us-east-1**. A aplicação é serverless. O Frontend é HTML, CSS e JavaScript puro, sem credenciais AWS e sem login. As Lambdas são Python 3.12 com Boto3 (sem dependências de terceiros). Nenhum recurso é provisionado por código: a implantação é manual pelo console.

## 1. Diagrama da arquitetura AWS

```mermaid
flowchart LR
  U[Navegador] -->|HTTPS| CF[CloudFront + OAC]
  CF --> BF[(S3 Frontend)]
  U -->|1 POST /uploads| APIGW[API Gateway HTTP API]
  APIGW --> LA[Lambda API]
  LA --> DDB[(DynamoDB Tabela_Status)]
  LA -->|POST e GET pre-assinados| BP[(S3 Processamento)]
  U -->|2 upload direto POST pre-assinado| BP
  BP -->|3 evento uploads/*.mp4| LV[Lambda Validadora]
  LV --> DDB
  LV -->|4 StartCelebrityRecognition / StartFaceDetection| REK[Amazon Rekognition Video]
  REK -->|5 le o video| BP
  REK -->|6 conclusao| SNS[SNS AmazonRekognition-*]
  SNS --> LR[Lambda Resultados]
  LR -->|7 GetCelebrityRecognition / GetFaceDetection paginado| REK
  LR -->|8 results/id.json| BP
  LR --> DDB
  U -->|9 GET /videos| APIGW
  U -->|10 URLs pre-assinadas video e JSON| BP
  LA & LV & LR --> CW[CloudWatch Logs]
```

Máquina de estados do vídeo (atributo `status` na Tabela_Status):

```mermaid
stateDiagram-v2
  [*] --> VALIDATING: put condicional
  VALIDATING --> REJECTED: validacao falha
  VALIDATING --> ANALYZING: jobs iniciados
  VALIDATING --> FAILED: erro no Start
  ANALYZING --> FAILED: job FAILED
  ANALYZING --> PROCESSING_RESULTS: 2 jobs ok (claim)
  PROCESSING_RESULTS --> COMPLETED: JSON gravado
  PROCESSING_RESULTS --> ANALYZING: erro (reverte)
```

Vídeos rejeitados por tamanho, formato, codec, duração ou pelo interruptor de uploads entram direto como `REJECTED` (o registro é criado já com esse status, sem passar por `VALIDATING`).


![Diagrama da arquitetura AWS do AI Movie Recognition na região us-east-1](<imagens/imagem (2).png>)

*Figura: Diagrama da arquitetura AWS do AI Movie Recognition na região us-east-1*

![Visão didática do fluxo completo, do envio do vídeo à galeria de atores](<imagens/imagem (1).png>)

*Figura: Visão didática do fluxo completo, do envio do vídeo à galeria de atores*

## 2. Componentes e responsabilidades

| Componente | Responsabilidade |
|---|---|
| **Frontend** (`frontend/`) | Interface, validação local do arquivo, upload com barra de progresso, Biblioteca, Player com marcações, Ficha_Ator e Galeria. Não usa credenciais AWS. Todo texto vindo do JSON é inserido com `textContent`. |
| **CloudFront + OAC** | Serve o Bucket_Frontend por HTTPS. É a única origem permitida no CORS da API e do Bucket_Processamento. |
| **Bucket_Frontend** (S3) | Arquivos estáticos. Privado, com Block Public Access, lido somente pelo CloudFront via Origin Access Control. |
| **API Gateway HTTP API** | Expõe as rotas da API_Backend (payload v2). |
| **API_Backend** (`backend/api/handler.py`) | Atende `POST /uploads`, `GET /videos`, `GET /videos/{videoId}` e `GET /config`. Gera o POST pré-assinado e as URLs GET pré-assinadas. Nunca recebe o conteúdo do vídeo. |
| **Bucket_Processamento** (S3) | Prefixos `uploads/` (vídeos), `results/` (JSON) e `portraits/` (fotos autorizadas, opcional). Privado, com Block Public Access. |
| **Lambda_Validadora** (`backend/validator/`) | Acionada pelo evento do S3. Valida tamanho, contêiner MP4, codec H.264 e duração. Cria o registro, inicia os dois jobs do Rekognition e grava os JobIds. |
| **Amazon Rekognition Video** | Executa Celebrity Recognition e Face Detection de forma assíncrona. Lê o vídeo diretamente do S3. |
| **Topico_SNS** (`AmazonRekognition-*`) | Recebe a notificação de conclusão de cada job. O prefixo `AmazonRekognition` é exigido para usar a política gerenciada do papel de serviço. |
| **Lambda_Resultados** (`backend/results/`) | Assinante do SNS. Aplica o claim, coleta os resultados paginados, correlaciona, grava `results/{videoId}.json` e marca `COMPLETED`. |
| **Tabela_Status** (DynamoDB) | Status e metadados de cada vídeo (chave `videoId`, capacidade sob demanda). O item `videoId = "CONFIG"` guarda o `uploadsEnabled`. |
| **CloudWatch Logs** | Logs JSON de uma linha das três Lambdas, com `videoId`, `event` e `status`. |

### Módulos do backend

| Módulo | Função |
|---|---|
| `validator/mp4.py` | Parser MP4 próprio com leituras parciais (`Range`). Lê `ftyp`, `moov/mvhd` e o `stsd` da faixa de vídeo (`avc1`/`avc3`). Aceita `moov` no fim do arquivo. |
| `validator/rules.py` | Decide a aprovação. Motivos: `FILE_TOO_LARGE`, `NOT_MP4`, `CODEC_NOT_H264`, `DURATION_EXCEEDED`, `UPLOADS_DISABLED`. |
| `common/tokens.py` | `token_for(videoId, tipo)`: hash SHA-256 determinístico (até 64 caracteres) usado como `ClientRequestToken`. |
| `results/claim.py` | `apply_notification`: atualização condicional que decide `IGNORE`, `FAIL`, `WAIT` ou `PROCESS`. |
| `results/collect.py` | Coleta com `NextToken` e `MaxResults=1000`. |
| `results/correlate.py` | Correlaciona rostos e celebridades e monta o JSON. |
| `common/config.py`, `log.py`, `ddb.py` | Variáveis de ambiente, log estruturado e acesso ao DynamoDB. |

### Módulos do frontend

| Módulo | Função |
|---|---|
| `api.js`, `uploader.js` | Chamadas à API e envio por `XMLHttpRequest` com progresso. |
| `library.js` | Lista de vídeos e consulta de status a cada 5 s enquanto o vídeo está em `VALIDATING`, `ANALYZING` ou `PROCESSING_RESULTS`. |
| `player.js`, `overlay.js`, `geometry.js`, `timeline.js` | Reprodução, `canvas` sobreposto (verde para reconhecido, vermelho para "Não identificado"), conversão de caixas normalizadas para pixels (com letterbox) e consulta temporal. |
| `spotlight.js`, `gallery.js`, `portraits.js` | Ator em destaque com histerese (1500 ms de retenção, 800 ms de desafio), Galeria sem duplicidade e foto do ator. |

## 3. Fluxos

### 3.1 Upload

1. O usuário escolhe um arquivo. O Frontend valida extensão `.mp4`, tipo `video/mp4` e tamanho. Se falhar, mostra o erro em português e não chama a API.
2. O Frontend chama `POST /uploads` com `{filename, contentType, sizeBytes}`.
3. A API_Backend valida o corpo (tipo `video/mp4`, nome presente, tamanho em `(0, MAX_FILE_BYTES]`). Depois lê o item `CONFIG`. Se `uploadsEnabled` for falso, responde **503** com mensagem em português.
4. Com o upload liberado, a API gera o `videoId` (UUID v4 sem hífens) e um POST pré-assinado para `uploads/{videoId}.mp4`, com `content-length-range`, `Content-Type` fixo e validade de **15 minutos**. O nome original vai no metadado `x-amz-meta-filename`.
5. O navegador envia o arquivo direto ao Bucket_Processamento (campos do POST primeiro, `file` por último), com barra de progresso.

### 3.2 Processamento

1. O S3 aciona a Lambda_Validadora para objetos em `uploads/` com sufixo `.mp4` (e somente neles).
2. A Lambda_Validadora, nesta ordem:
   - lê o tamanho real (`head_object`) e o nome original;
   - verifica o `uploadsEnabled`;
   - inspeciona o MP4 por leituras parciais e aplica as regras (tamanho, `ftyp`, codec `avc1`/`avc3`, duração de `mvhd`, padrão 120 s);
   - em caso de falha, grava `REJECTED` com o motivo, apaga o objeto e **não chama o Rekognition**;
   - grava o registro com `put_item` condicional (`attribute_not_exists(videoId)`) e status `VALIDATING`. Se o registro já existe (evento repetido), encerra sem chamar o Rekognition;
   - chama `StartCelebrityRecognition` (`JobTag` `celebrity`) e `StartFaceDetection` (`JobTag` `face`), cada um com `ClientRequestToken` determinístico, `NotificationChannel` (tópico SNS e papel do Rekognition);
   - grava os JobIds e muda o status para `ANALYZING`. Se um `Start*` falhar, grava `FAILED` com a mensagem.
3. Quando cada job termina, o Rekognition publica no Topico_SNS, que invoca a Lambda_Resultados.
4. A Lambda_Resultados identifica o `videoId` (chave `uploads/{videoId}.mp4` da mensagem, com `JobTag`/`JobId` como alternativa) e aplica o claim:
   - `FAILED` no job: o vídeo vai para `FAILED` com o `StatusMessage`;
   - `SUCCEEDED`: marca `celebDone` ou `faceDone` com atualização condicional;
   - com os dois jobs concluídos e status `ANALYZING`, faz `SET status = PROCESSING_RESULTS` com condição `status = ANALYZING`. Só uma invocação vence o claim;
   - notificações para vídeo já `PROCESSING_RESULTS` ou `COMPLETED` são ignoradas.
5. Quem vence o claim coleta todas as páginas de `GetCelebrityRecognition` e `GetFaceDetection`, correlaciona, grava `results/{videoId}.json` e atualiza para `COMPLETED` com `durationMs`, `detectionCount`, `actorCount` e `resultsKey`.
6. Se a coleta ou a gravação falhar, o status volta para `ANALYZING` e a exceção é relançada, para o SNS reentregar a mensagem.

### 3.3 Correlação (resumo)

O Rekognition devolve rostos (Face Detection) e celebridades (Celebrity Recognition) em listas separadas. O Correlacionador as une:

1. Forma pares rosto/celebridade com diferença de tempo ≤ `TOLERANCE_MS` (500 ms) e IoU ≥ `MIN_IOU` (0,3).
2. Se um rosto tem celebridades distintas com IoU muito próximo (diferença < 0,1), ele fica `unidentified`.
3. Atribui de forma gulosa, por IoU decrescente, um-para-um. Celebridade com confiança abaixo de `MIN_CONFIDENCE` (90) não é atribuída.
4. Rosto sem par vira `unidentified`. Celebridade sem rosto correspondente, acima da confiança mínima, vira `recognized` com a própria caixa.
5. A saída traz `detections` ordenadas por instante e `actors` com um item por `celebrityId`. A confiança da identificação (`identityConfidence`) é a da celebridade. A do rosto fica em `faceConfidence`.

### 3.4 Reprodução

1. `GET /videos` lista os vídeos (Scan da Tabela_Status sem o item `CONFIG`, mais recentes primeiro).
2. Ao selecionar um vídeo `COMPLETED`, o Frontend chama `GET /videos/{videoId}`. A API lê o JSON, gera as URLs GET pré-assinadas do vídeo e do JSON (validade máxima de **1 hora**) e as URLs dos retratos que existem em `portraits/` (`portraitUrls`).
3. O navegador baixa o vídeo e o JSON direto do Bucket_Processamento. **Nenhuma chamada ao Rekognition** ocorre na reprodução.
4. O Player desenha as marcações a cada quadro (`requestVideoFrameCallback`, com `requestAnimationFrame` como alternativa). Uma Detecção fica ativa até 500 ms após seu instante. Após um seek, tudo é recalculado.
5. A Ficha_Ator mostra o ator em destaque, e a Galeria acumula os atores distintos. A foto vem de `portraits/{celebrityId}.jpg` quando existe. Caso contrário, o Frontend recorta o rosto do quadro do vídeo em um `canvas` (exige `crossOrigin="anonymous"` e o CORS do bucket).
6. Para vídeos que não estão `COMPLETED`, a API devolve apenas o status (sem URLs), e o Frontend bloqueia a reprodução e mostra o motivo se for `REJECTED` ou `FAILED`.

## 4. Integrações

| Origem | Destino | Mecanismo |
|---|---|---|
| Navegador | CloudFront | HTTPS, arquivos estáticos via OAC |
| Navegador | API Gateway | `fetch` (CORS restrito ao CloudFront) |
| Navegador | Bucket_Processamento | POST pré-assinado (upload) e GET pré-assinado (vídeo, JSON, retratos), com CORS |
| Bucket_Processamento | Lambda_Validadora | Notificação de evento `s3:ObjectCreated:*`, prefixo `uploads/`, sufixo `.mp4` (`iam/processing-bucket-notification.json`) |
| Lambda_Validadora | Rekognition | `StartCelebrityRecognition`, `StartFaceDetection` com `ClientRequestToken`, `NotificationChannel` e `JobTag` |
| Rekognition | Bucket_Processamento | Leitura do vídeo, com as permissões do chamador do `Start*` (papel da Lambda_Validadora) |
| Rekognition | Topico_SNS | `sns:Publish` assumindo o papel de serviço do Rekognition |
| Topico_SNS | Lambda_Resultados | Assinatura Lambda (exige permissão de invocação para `sns.amazonaws.com` no recurso da função) |
| Lambda_Resultados | Rekognition | `GetCelebrityRecognition`, `GetFaceDetection` paginados |
| Lambdas | DynamoDB, S3, CloudWatch | Boto3 e logs JSON |

O fluxo principal usa apenas quatro operações do Rekognition Video: `StartCelebrityRecognition`, `GetCelebrityRecognition`, `StartFaceDetection` e `GetFaceDetection`. A evolução opcional (seção 8) acrescenta `CreateCollection`, `IndexFaces`, `ListFaces`, `StartFaceSearch` e `GetFaceSearch`.

## 5. Segurança

- **Sem credenciais no navegador.** Todo acesso a dados passa pela API ou por URLs pré-assinadas com validade curta.
- **Buckets privados.** Block Public Access habilitado nos dois. O Bucket_Frontend só aceita leitura do CloudFront (OAC). O Bucket_Processamento só é acessado por URLs pré-assinadas e pelas funções IAM.
- **Upload controlado.** O POST pré-assinado fixa chave, `Content-Type` e `content-length-range`, e expira em 15 minutos. A API rejeita tipo diferente de `video/mp4`, nome ausente e tamanho fora do limite.
- **Validação no servidor.** A Lambda_Validadora confere tamanho real, estrutura MP4, codec e duração antes de qualquer chamada paga. Objetos rejeitados são apagados.
- **Controle de custo.** O item `CONFIG` com `uploadsEnabled = false` bloqueia novos envios (API responde 503, e a Validadora rejeita objetos que já chegaram) sem novo deploy.
- **Idempotência.** `put_item` condicional, `ClientRequestToken` determinístico e atualizações condicionais impedem análises duplicadas e processamento duplicado diante de eventos S3 e notificações SNS repetidos (entrega "pelo menos uma vez").
- **CORS.** API e Bucket_Processamento aceitam apenas a origem do CloudFront (`iam/processing-bucket-cors.json`, variável `CORS_ORIGIN`).
- **XSS.** Nomes e textos do JSON são inseridos com `textContent`, nunca `innerHTML`.
- **Privacidade.** O Frontend só exibe nomes, confianças e fotos do JSON de resultados ou de arquivos autorizados em `portraits/`. O `.gitignore` exclui vídeos, resultados e arquivos de ambiente.
- **Logs.** Logs estruturados com `videoId`, sem dados sensíveis.

## 6. Permissões IAM

As três Lambdas usam **funções IAM distintas**, com permissões delimitadas por ARN e prefixo. Todas as políticas de referência ficam em `iam/`. Substitua os marcadores `<...>` (conta, região, buckets, tabela, nomes de funções) pelos valores reais.

| Arquivo | Uso |
|---|---|
| `iam/lambda-trust-policy.json` | Relação de confiança das três funções das Lambdas (`lambda.amazonaws.com`, com `aws:SourceAccount`). |
| `iam/api-role-policy.json` | Permissões da função da API_Backend. |
| `iam/validator-role-policy.json` | Permissões da função da Lambda_Validadora. |
| `iam/results-role-policy.json` | Permissões da função da Lambda_Resultados. |
| `iam/rekognition-service-role-trust.json` | Relação de confiança do papel de serviço do Rekognition (`rekognition.amazonaws.com`, com `aws:SourceAccount`). |
| `iam/rekognition-service-role-policy.json` | Permite ao papel do Rekognition publicar (`sns:Publish`) somente no Topico_SNS. |
| `iam/sns-topic-access-policy.json` | Política do tópico: publicação apenas pelo papel do Rekognition e negação de acesso sem TLS. |
| `iam/frontend-bucket-policy.json` | Política do Bucket_Frontend: `s3:GetObject` apenas para o CloudFront, com `AWS:SourceArn` da distribuição. |
| `iam/processing-bucket-cors.json` | CORS do Bucket_Processamento (GET e POST, só a origem do CloudFront). |
| `iam/processing-bucket-notification.json` | Notificação de evento do Bucket_Processamento para a Lambda_Validadora (`uploads/`, `.mp4`). |

### Permissões por função

| Função | S3 (Bucket_Processamento) | DynamoDB (Tabela_Status) | Rekognition | Outras |
|---|---|---|---|---|
| **API_Backend** | `PutObject` em `uploads/*` (necessário para o POST pré-assinado valer), `GetObject` em `uploads/*`, `results/*`, `portraits/*` (necessário para as URLs GET pré-assinadas e para ler o JSON), `ListBucket` com prefixos `uploads/`, `results/`, `portraits/` | `GetItem`, `Scan` | nenhuma | logs do próprio grupo |
| **Lambda_Validadora** | `GetObject` e `DeleteObject` em `uploads/*` | `GetItem`, `PutItem`, `UpdateItem` | `StartCelebrityRecognition`, `StartFaceDetection` | `iam:PassRole` somente do papel do Rekognition, com `iam:PassedToService = rekognition.amazonaws.com`. Logs do próprio grupo |
| **Lambda_Resultados** | `PutObject` em `results/*` | `GetItem`, `UpdateItem` | `GetCelebrityRecognition`, `GetFaceDetection` | logs do próprio grupo |

Observações:

- As ações do Rekognition usam `Resource: "*"` porque as operações de vídeo não aceitam restrição por recurso.
- A Lambda_Validadora precisa de `s3:GetObject` em `uploads/*` por dois motivos: ela mesma lê os trechos do MP4, e o Rekognition lê o vídeo com as permissões de quem chama `Start*`.
- A API_Backend usa `ListBucket` para distinguir "objeto inexistente" (404) de "sem permissão" (403) ao verificar se existe um retrato.
- A Lambda_Resultados não lê nem apaga vídeos e não inicia análises. A API_Backend não acessa o Rekognition.
- Fora das políticas de identidade, ainda são necessárias duas permissões de recurso: o S3 precisa poder invocar a Lambda_Validadora (`lambda:InvokeFunction` para `s3.amazonaws.com`, com a conta e o bucket de origem) e o SNS precisa poder invocar a Lambda_Resultados (para `sns.amazonaws.com`, com o ARN do tópico). Os passos estão no `IMPLANTACAO.md`.

## 7. Modelo de dados

Tabela_Status (chave de partição `videoId`, string):

| Atributo | Descrição |
|---|---|
| `videoId` | UUID sem hífens, ou `CONFIG` para o item de configuração. |
| `filename`, `sizeBytes`, `createdAt`, `updatedAt` | Metadados do envio. |
| `status` | `VALIDATING`, `REJECTED`, `ANALYZING`, `PROCESSING_RESULTS`, `COMPLETED` ou `FAILED`. |
| `reason` | Motivo de `REJECTED` ou `FAILED`. |
| `celebJobId`, `faceJobId`, `celebDone`, `faceDone` | JobIds do Rekognition e conclusão de cada job. |
| `durationMs`, `detectionCount`, `actorCount`, `resultsKey` | Metadados finais. |
| `uploadsEnabled` | Somente no item `CONFIG` (BOOL). |
| `faceSearchJobId`, `faceSearchStatus`, `faceSearchKey` | Opcionais (seção 8): JobId, estado (`IN_PROGRESS`, `COMPLETED`, `FAILED`) e chave do `facesearch.json`. |

Variáveis de ambiente das funções: `BUCKET_PROC`, `TABLE_NAME`, `SNS_TOPIC_ARN`, `REKOGNITION_ROLE_ARN`, `MAX_FILE_BYTES` (padrão 100 MiB), `MAX_DURATION_SECONDS` (padrão 120), `CORS_ORIGIN`, `TOLERANCE_MS` (500), `MIN_CONFIDENCE` (90), `MIN_IOU` (0,3) e `URL_EXPIRES` (máximo 3600).

Estrutura do `results/{videoId}.json`:

```json
{
  "version": 1,
  "videoId": "…",
  "durationMs": 60000,
  "params": {"toleranceMs": 500, "minConfidence": 90, "minIou": 0.3},
  "detections": [
    {"t": 18000, "box": {"left": 0.2, "top": 0.1, "width": 0.2, "height": 0.3},
     "status": "recognized", "celebrityId": "1a2b3c", "name": "…",
     "identityConfidence": 99.1, "faceConfidence": 99.9},
    {"t": 18000, "box": {"left": 0.6, "top": 0.2, "width": 0.1, "height": 0.2},
     "status": "unidentified", "faceConfidence": 97.2}
  ],
  "actors": [{"celebrityId": "1a2b3c", "name": "…", "maxConfidence": 99.1,
              "firstMs": 12000, "lastMs": 55000, "bestBox": {"left": 0.2, "top": 0.1, "width": 0.2, "height": 0.3}, "bestT": 18000}]
}
```

## 8. Evolução opcional: pesquisa facial em coleção personalizada

Recurso **desligado por padrão**. Ele compara os rostos do vídeo com uma coleção do Rekognition montada a partir das imagens autorizadas de `portraits/`. Não altera o fluxo principal: o `status`, os campos `celebDone` e `faceDone` e o `results/{videoId}.json` permanecem como estão.

```mermaid
flowchart LR
  U[Navegador] -->|POST /collection, /collection/index| LA[Lambda API]
  U -->|POST /videos/id/facesearch| LA
  LA -->|CreateCollection, IndexFaces| REK[Rekognition]
  LA -->|StartFaceSearch JobTag facesearch| REK
  REK -->|conclusao| SNS[SNS AmazonRekognition-*]
  SNS --> LR[Lambda Resultados]
  LR -->|GetFaceSearch paginado| REK
  LR -->|results/id.facesearch.json| BP[(S3 Processamento)]
  LR -->|faceSearchStatus| DDB[(DynamoDB)]
  U -->|GET /videos/id: faceSearchUrl| LA
  U -->|URL pre-assinada| BP
```

**Variáveis de ambiente** (função API; todas lidas por `common/config.py`):

| Variável | Valor | Padrão |
|---|---|---|
| `FACE_SEARCH_ENABLED` | `true` liga o recurso (aceita `1`, `true`, `yes`, `sim`) | desligado |
| `COLLECTION_ID` | ID da coleção do Rekognition | `amazon-rekognition-video-faces` |
| `SNS_TOPIC_ARN` | Mesmo tópico `AmazonRekognition-*` já usado pela Validadora | (vazio) |
| `REKOGNITION_ROLE_ARN` | Mesmo papel de serviço do Rekognition já usado pela Validadora | (vazio) |

A Lambda_Resultados também lê `COLLECTION_ID` (apenas para gravar o ID da coleção no JSON). Se omitida, usa o padrão.

**Rotas novas** (todas respondem `403` se `FACE_SEARCH_ENABLED` estiver desligado):

| Rota | Efeito |
|---|---|
| `POST /collection` | `CreateCollection`. Idempotente (`created: false` se já existe). |
| `POST /collection/index` | `IndexFaces` de cada imagem de `portraits/` (`jpg`, `jpeg`, `png`), com `ExternalImageId = celebrityId`. Ignora os já indexados e informa `indexed`, `skipped` e `failed`. |
| `POST /videos/{videoId}/facesearch` | `StartFaceSearch` com `ClientRequestToken` determinístico, `FaceMatchThreshold = 80` e `JobTag = facesearch`. Exige vídeo `COMPLETED` (`409` caso contrário). Grava `faceSearchJobId` e `faceSearchStatus = IN_PROGRESS`. |
| `GET /videos/{videoId}` | Inclui `faceSearchStatus` e, com vídeo e pesquisa `COMPLETED`, `faceSearchUrl`. |
| `GET /config` | Inclui `faceSearchEnabled`. |

**Resultados.** A Lambda_Resultados reconhece a notificação do job `facesearch`, coleta `GetFaceSearch` com paginação, grava `results/{videoId}.facesearch.json` (`detections` com `t`, `box`, `faceConfidence` e `matches` ordenados por similaridade) e atualiza apenas `faceSearchStatus` (`COMPLETED` ou `FAILED`) e `faceSearchKey`. Esse job não passa pelo claim do fluxo principal.

**Frontend.** O alternador **Nativo | Coleção** só aparece se `GET /config` trouxer `faceSearchEnabled: true`. Ao escolher Coleção, o navegador consulta `GET /videos/{videoId}` de novo, baixa o `faceSearchUrl` e converte as detecções com `js/facesearch.js` (função pura): `recognized` se o melhor match tiver similaridade ≥ 80, senão `unidentified`. Os nomes vêm dos atores do JSON nativo, ou do próprio `celebrityId` quando não houver. Player, overlay, destaque e galeria são os mesmos do modo nativo, e voltar a Nativo restaura os dados originais sem nova requisição.

**Permissões adicionais.** A função da API precisa de `rekognition:CreateCollection`, `IndexFaces`, `ListFaces`, `DescribeCollection` e `StartFaceSearch` na coleção, de `iam:PassRole` para o papel do Rekognition e de `dynamodb:UpdateItem`. A função da Lambda_Resultados precisa de `rekognition:GetFaceSearch`. Os arquivos `iam/api-role-policy.json` e `iam/results-role-policy.json` já trazem essas instruções.

**Custo.** Cada pesquisa facial é uma análise paga por minuto de vídeo, somada às duas do fluxo principal. O `IndexFaces` é cobrado por imagem e a coleção tem cobrança de armazenamento por vetor facial. Consulte a página de preços do Amazon Rekognition.

## 9. Tratamento de falhas

| Situação | Tratamento |
|---|---|
| Arquivo local inválido | Mensagem em português no Frontend, sem chamada à API. |
| Uploads desabilitados | API responde 503. Se o objeto já chegou, a Validadora grava `REJECTED/UPLOADS_DISABLED`. |
| MP4 inválido, não H.264, longo ou grande | `REJECTED` com motivo, objeto removido, sem Rekognition. |
| Evento S3 repetido | A escrita condicional falha e a Validadora encerra sem novo job. |
| Falha em `Start*` | `FAILED` com a mensagem. Nova tentativa com o mesmo `ClientRequestToken` não duplica o job. |
| Notificação SNS repetida ou fora de ordem | Atualização condicional: só um claim vence. |
| Job `FAILED` no Rekognition | Vídeo `FAILED` com o `StatusMessage`. |
| Erro ao coletar ou gravar | Status volta a `ANALYZING` e a exceção faz o SNS reentregar. |
| JSON ausente em vídeo `COMPLETED` | API responde 500 com orientação para consultar o CloudWatch. |
