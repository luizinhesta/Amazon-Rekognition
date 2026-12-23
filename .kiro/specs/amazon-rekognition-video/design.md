# Design Document

## Overview

A aplicação **Amazon-Rekognition-Video** é serverless e usa apenas Python (Boto3, sem dependências de terceiros em produção) nas Lambdas e HTML/CSS/JavaScript puro no Frontend. O fluxo é assíncrono: o navegador envia o MP4 direto ao S3 por POST pré-assinado, um evento do S3 aciona a validação, o Rekognition analisa o vídeo e avisa por SNS, e uma segunda Lambda consolida tudo em um JSON.

Decisões principais:

| Decisão | Escolha | Motivo |
|---|---|---|
| Upload | POST pré-assinado (`generate_presigned_post`) | Permite `content-length-range` e `Content-Type` fixos na política, o que não é possível com PUT pré-assinado. |
| Validação de duração e codec | Parser MP4 próprio em Python, com leituras parciais (`Range`) | Sem ffprobe/layers. Lê `ftyp`, `moov/mvhd` e `moov/trak/mdia/minf/stbl/stsd` (`avc1`/`avc3`). |
| Idempotência | `put_item` com `attribute_not_exists(videoId)` + `ClientRequestToken` determinístico + atualizações condicionais | Eventos S3 e SNS têm entrega "pelo menos uma vez". |
| Kill switch | Item `videoId = "CONFIG"` na Tabela_Status com `uploadsEnabled` | Desabilita sem novo deploy. |
| Fotos dos atores | `portraits/{celebrityId}.jpg` autorizado, senão recorte do quadro do vídeo via `canvas` | O Rekognition não fornece fotos. Nada é inventado. |
| Correlação | Backend (Python), gravada no JSON | O resultado fica reutilizável sem reprocessar. |
| Seleção do ator e suavização | Módulos JS puros, sem DOM | Testáveis com property-based testing. |
| Biblioteca | `Scan` com filtro na Tabela_Status | Uso pessoal e volume pequeno. Não exige GSI. |

Compatibilidade verificada com a documentação oficial: `StartCelebrityRecognition` e `StartFaceDetection` aceitam `Video.S3Object`, `ClientRequestToken`, `NotificationChannel` (`SNSTopicArn`, `RoleArn`) e `JobTag`. `GetCelebrityRecognition` e `GetFaceDetection` retornam `NextToken`, `MaxResults` até 1000 e `Timestamp` em milissegundos. O nome do tópico SNS deve começar com `AmazonRekognition` para usar a política gerenciada `AmazonRekognitionServiceRole`. O Rekognition Video aceita MP4/MOV com H.264. O Celebrity Recognition retorna apenas celebridades reconhecidas, e a caixa fica em `Celebrity.BoundingBox`/`Celebrity.Face.BoundingBox`.

## Architecture

```mermaid
flowchart LR
  U[Navegador] -->|HTTPS| CF[CloudFront + OAC]
  CF --> BF[(S3 Frontend)]
  U -->|1 POST /uploads| APIGW[API Gateway HTTP API]
  APIGW --> LA[Lambda API]
  LA --> DDB[(DynamoDB)]
  LA -->|presigned POST/GET| BP[(S3 Processamento)]
  U -->|2 upload direto| BP
  BP -->|3 evento uploads/*.mp4| LV[Lambda Validadora]
  LV --> DDB
  LV -->|4 Start*| REK[Amazon Rekognition]
  REK -->|5 le video| BP
  REK -->|6 conclusao| SNS[SNS AmazonRekognition-*]
  SNS --> LR[Lambda Resultados]
  LR -->|Get* paginado| REK
  LR -->|results/id.json| BP
  LR --> DDB
  U -->|7 GET /videos| APIGW
  U -->|8 URLs pre-assinadas| BP
  LA & LV & LR --> CW[CloudWatch Logs]
```

Máquina de estados do vídeo:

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

Estrutura de diretórios:

```
Amazon-Rekognition-Video/
  README.md  ARQUITETURA.md  IMPLANTACAO.md  TESTES.md  .gitignore
  frontend/  index.html  css/styles.css  config.js
             js/{app,api,uploader,library,player,overlay,geometry,timeline,spotlight,gallery,portraits}.js
             img/
  backend/
    api/handler.py
    validator/{handler.py,mp4.py,rules.py}
    results/{handler.py,collect.py,correlate.py,claim.py}
    common/{config.py,log.py,ddb.py,tokens.py}
    tests/ (pytest + hypothesis)
  iam/ *.json (políticas de referência)
  frontend/tests/ (node:test + fast-check, apenas dev)
```

## Components and Interfaces

### API_Backend (`backend/api/handler.py`)

Rotas (HTTP API, payload v2):

| Rota | Função | Resposta |
|---|---|---|
| `POST /uploads` | Corpo `{filename, contentType, sizeBytes}`. Valida, checa `uploadsEnabled`, gera `videoId`, cria o POST pré-assinado. | `200 {videoId, url, fields, maxBytes, expiresIn}` · `400` · `503` |
| `GET /videos` | Lista vídeos (Scan, sem item `CONFIG`), ordenados por `createdAt` desc. | `200 {items:[{videoId, filename, status, createdAt, reason?}]}` |
| `GET /videos/{videoId}` | Status e metadados. Se `COMPLETED`, inclui `videoUrl` e `resultsUrl` (validade 3600 s). | `200` · `404` |
| `GET /config` | Limites públicos (`maxBytes`, `maxDurationSeconds`, `uploadsEnabled`). | `200` |

Funções puras: `validate_upload_request(body, max_bytes) -> (ok, error)` e `build_urls(item, presigner) -> dict` (sem URLs se `status != "COMPLETED"`).

### Lambda_Validadora (`backend/validator`)

- `handler.lambda_handler(event)`: para cada registro S3, extrai `videoId` da chave `uploads/{videoId}.mp4`.
- `rules.validate(size, info, max_bytes, max_seconds) -> (ok, reason)`; motivos: `FILE_TOO_LARGE`, `NOT_MP4`, `CODEC_NOT_H264`, `DURATION_EXCEEDED`, `UPLOADS_DISABLED`.
- `mp4.inspect(read_range, size) -> Mp4Info{brand_ok, duration_ms, video_codec}`: percorre caixas (`size`/`type`, `size==1` para 64 bits). Se `moov` estiver no fim do arquivo, lê o trailer por `Range`. Limite de 16 MiB de leitura para o `moov`.
- `tokens.token_for(video_id, kind) -> str`: `sha256(f"{video_id}:{kind}")` hex truncado em 64 caracteres (limite do Rekognition).
- Ordem: kill switch, tamanho, `inspect`, regras, `put_item` condicional, `Start*`, `update_item` com JobIds.

### Lambda_Resultados (`backend/results`)

- `claim.apply_notification(table, video_id, tag, status) -> Action` (`IGNORE`, `FAIL`, `WAIT`, `PROCESS`): atualiza `celebDone`/`faceDone` condicionalmente e, quando ambos são verdadeiros e o status é `ANALYZING`, faz `SET status = PROCESSING_RESULTS` com `ConditionExpression status = ANALYZING`.
- `collect.get_all(fn, items_key, **kw)`: loop `NextToken` até esgotar.
- `correlate.correlate(celebs, faces, cfg) -> dict` (puro).
- Em erro após o claim, reverte para `ANALYZING` e relança a exceção (SNS reentrega).

### Algoritmo de correlação

Entradas: `faces[{t, box, faceConfidence}]` e `celebs[{t, box, id, name, confidence}]`; caixas com `left, top, width, height` normalizados.

1. Candidatos: pares `(face, celeb)` com `|t_f − t_c| ≤ toleranceMs` e `IoU ≥ 0.3`.
2. Se uma face tem candidatos de `celebrityId` distintos com IoU cuja diferença para o melhor é menor que 0,1, a face é marcada `unidentified` (ambiguidade) e seus candidatos ficam indisponíveis.
3. Atribuição gulosa por IoU decrescente, um-para-um. Pares com `confidence < minConfidence` não são atribuídos.
4. Faces sem par viram `unidentified`. Celebridades sem face correspondente, e acima da confiança mínima, geram `recognized` com a própria caixa (o Rekognition detectou o rosto na análise de celebridades).
5. Saída ordenada por `t`.

### Esquema de `results/{videoId}.json`

```json
{
  "version": 1,
  "videoId": "…",
  "durationMs": 60000,
  "params": {"toleranceMs": 500, "minConfidence": 90, "minIou": 0.3},
  "detections": [
    {"t": 18000, "box": {"left":0.2,"top":0.1,"width":0.2,"height":0.3},
     "status": "recognized", "celebrityId": "1a2b3c", "name": "…",
     "identityConfidence": 99.1, "faceConfidence": 99.9},
    {"t": 18000, "box": {…}, "status": "unidentified", "faceConfidence": 97.2}
  ],
  "actors": [{"celebrityId": "1a2b3c", "name": "…", "maxConfidence": 99.1,
              "firstMs": 12000, "lastMs": 55000, "bestBox": {…}, "bestT": 18000}]
}
```

### Frontend (`frontend/js`)

| Módulo | Responsabilidade |
|---|---|
| `api.js` | `fetch` das rotas e tratamento de erro. |
| `uploader.js` | `validateFile(file, limits)` (puro) e envio com `XMLHttpRequest` (`upload.onprogress`) por `FormData` com `fields` + `file` por último. |
| `library.js` | Listagem, seleção, polling a cada 5 s com `clearTimeout` ao sair de estados intermediários. |
| `geometry.js` | `videoContentRect(containerW, containerH, videoW, videoH)` e `boxToPixels(box, rect)`. |
| `timeline.js` | `buildIndex(detections)`, `activeAt(index, tMs, tol)` e `smooth(prev, next, alpha)`. Depende só de `tMs`. |
| `spotlight.js` | `createSpotlight(cfg)` com `step(tMs, activeDetections) -> {actor|null}`; histerese de 1500 ms de retenção e 800 ms de desafio. |
| `gallery.js` | `createGallery()` com `observe(actor) -> {added, highlighted}`, `items()`, `count()`, `reset()`. |
| `portraits.js` | Tenta `portraits/{id}.jpg` via URL pré-assinada (a rota `GET /videos/{id}` devolve `portraitUrls` apenas dos ids existentes). Se não houver, captura o quadro de `bestT` em `canvas` e recorta `bestBox` (requer `crossOrigin="anonymous"` e CORS no bucket). |
| `overlay.js` | `canvas` sobreposto ao vídeo: verde `#39ff14` com nome e vermelho `#e53935` com "Não identificado", via `requestVideoFrameCallback` ou `requestAnimationFrame`. |
| `player.js`, `app.js` | Integração, controles nativos estilizados e estado da ficha. |

Parâmetros: `toleranceMs=500`, `holdMs=1500`, `challengeMs=800`, `minConfidence=90`.

## Data Models

Tabela_Status (`videoId` como chave de partição, string; capacidade sob demanda):

| Atributo | Tipo | Descrição |
|---|---|---|
| `videoId` | S | UUID ou `CONFIG`. |
| `filename`, `sizeBytes`, `createdAt`, `updatedAt` | S/N | Metadados. |
| `status` | S | `VALIDATING`, `REJECTED`, `ANALYZING`, `PROCESSING_RESULTS`, `COMPLETED`, `FAILED`. |
| `reason` | S | Motivo para `REJECTED`/`FAILED`. |
| `celebJobId`, `faceJobId` | S | JobIds do Rekognition. |
| `celebDone`, `faceDone` | BOOL | Conclusão dos jobs. |
| `durationMs`, `detectionCount`, `actorCount`, `resultsKey` | N/S | Metadados finais. |
| `uploadsEnabled` | BOOL | Somente no item `CONFIG`. |

Variáveis de ambiente: `BUCKET_PROC`, `TABLE_NAME`, `SNS_TOPIC_ARN`, `REKOGNITION_ROLE_ARN`, `MAX_FILE_BYTES`, `MAX_DURATION_SECONDS`, `CORS_ORIGIN`, `TOLERANCE_MS`, `MIN_CONFIDENCE`, `MIN_IOU`, `URL_EXPIRES`.

## Error Handling

| Situação | Tratamento |
|---|---|
| Arquivo local inválido | Mensagem pt-BR no Frontend, sem chamada à API. |
| Uploads desabilitados | API responde 503. Se o objeto já chegou, a Validadora grava `REJECTED/UPLOADS_DISABLED`. |
| MP4 inválido, não H.264, longo ou grande | `REJECTED` com motivo, objeto removido, sem Rekognition. |
| Evento S3 repetido | `ConditionalCheckFailedException` é tratada como sucesso silencioso. |
| Falha em `Start*` | `FAILED` com mensagem. Uma nova tentativa com o mesmo `ClientRequestToken` não duplica o job. |
| Notificação SNS repetida ou fora de ordem | Atualização condicional. Somente um claim vence. |
| `FAILED` do Rekognition | `FAILED` do vídeo com o `StatusMessage`. |
| Erro ao coletar/gravar | Reversão para `ANALYZING` e exceção para reentrega do SNS. |
| JSON ausente em vídeo `COMPLETED` | API devolve 500 com mensagem. O Frontend orienta a consultar o CloudWatch. |
| Browser sem `requestVideoFrameCallback` | Fallback para `requestAnimationFrame`. |

Logs JSON de uma linha (`common/log.py`) com `videoId`, `event`, `status` e nunca dados sensíveis.

## Testing Strategy

- **Property-based:** Python com `hypothesis` (mínimo 100 exemplos por propriedade) e JavaScript com `fast-check` sobre `node:test`, apenas como dependências de desenvolvimento. Cada teste é anotado com `Feature: amazon-rekognition-video, Property N: …`.
- **Unitários e de exemplo:** handlers com `boto3` simulado (stubs manuais), rotas da API, estados da Biblioteca e conteúdo da Ficha_Ator.
- **Integração e fumaça (manuais, descritos em TESTES.md):** eventos S3/SNS, CORS, Block Public Access, OAC, IAM, CloudWatch, layout responsivo e visual.
- Configuração, IaC e UI de renderização não usam property-based testing.

## Correctness Properties

*Uma propriedade é uma característica que deve valer em todas as execuções válidas do sistema. Ela liga a especificação legível por pessoas a garantias verificáveis por máquina.*

### Property 1: Validação local de arquivo

*Para qualquer* nome, tipo MIME e tamanho, `validateFile` aceita se e somente se a extensão é `.mp4` (sem diferenciar maiúsculas), o tipo é `video/mp4` e `0 < tamanho ≤ limite`.

**Validates: Requirements 1.2**

### Property 2: Round trip do parser MP4

*Para qualquer* duração, `timescale` e codec (`avc1`, `avc3` ou outro) usados para montar um MP4 sintético (com `moov` no início ou no fim), `mp4.inspect` retorna a duração em milissegundos equivalente (erro menor que 1 ms) e o codec informado.

**Validates: Requirements 2.3, 2.4**

### Property 3: Decisão de validação

*Para qualquer* tamanho, duração, codec e limites, `rules.validate` aprova se e somente se `tamanho ≤ MAX_FILE_BYTES`, `duração ≤ MAX_DURATION_SECONDS` e o codec é `avc1` ou `avc3`.

**Validates: Requirements 2.2, 2.4**

### Property 4: Tokens determinísticos

*Para qualquer* `videoId`, `token_for` retorna o mesmo valor em chamadas repetidas, tem no máximo 64 caracteres e difere entre os tipos `celebrity` e `face`, e entre `videoId` distintos.

**Validates: Requirements 3.3, 3.4**

### Property 5: Eventos S3 repetidos não duplicam análises

*Para qualquer* número `n ≥ 1` de entregas do mesmo evento de upload, a Lambda_Validadora chama `StartCelebrityRecognition` e `StartFaceDetection` no máximo uma vez cada.

**Validates: Requirements 3.2**

### Property 6: Claim único de processamento

*Para qualquer* sequência de notificações SNS com repetições e ordem arbitrária para os dois jobs de um vídeo, exatamente uma aplicação resulta em `PROCESS` e nenhuma notificação posterior ao claim ou à conclusão resulta em `PROCESS`.

**Validates: Requirements 4.4, 4.8**

### Property 7: Paginação completa

*Para qualquer* lista de itens particionada em páginas de tamanhos arbitrários com `NextToken`, `get_all` retorna todos os itens na ordem original e consome todas as páginas.

**Validates: Requirements 4.5**

### Property 8: Restrições da associação

*Para qualquer* conjunto de rostos e celebridades, toda Detecção `recognized` proveniente de associação satisfaz diferença de tempo ≤ tolerância, IoU ≥ 0,3 e confiança ≥ mínima. Cada registro de celebridade e cada rosto aparece em no máximo uma Detecção. Todo rosto sem associação válida aparece como `unidentified`.

**Validates: Requirements 5.1, 5.2, 5.4, 5.5**

### Property 9: Ambiguidade vira não identificado

*Para qualquer* rosto com duas celebridades distintas cujos IoU diferem em menos de 0,1, a Detecção resultante é `unidentified`.

**Validates: Requirements 5.3**

### Property 10: Estrutura do JSON de resultados

*Para qualquer* entrada, o JSON tem `detections` ordenadas por `t` não decrescente, `actors` com `celebrityId` únicos e igual ao conjunto de ids das Detecções `recognized`, `identityConfidence` presente somente em `recognized` e igual à confiança da celebridade, `faceConfidence` separado, e `json.loads(json.dumps(x)) == x`.

**Validates: Requirements 5.6, 5.7**

### Property 11: URLs apenas para vídeos concluídos

*Para qualquer* status diferente de `COMPLETED`, `build_urls` não inclui `videoUrl` nem `resultsUrl`. Para `COMPLETED`, inclui ambos com validade ≤ 3600 s.

**Validates: Requirements 6.3, 6.4**

### Property 12: Rejeição de solicitações inválidas

*Para qualquer* `contentType` diferente de `video/mp4`, nome vazio ou tamanho fora de `(0, MAX_FILE_BYTES]`, `validate_upload_request` rejeita. Para entradas válidas, aceita.

**Validates: Requirements 1.5, 11.4**

### Property 13: Conversão de coordenadas

*Para qualquer* contêiner, dimensões do vídeo e caixa normalizada em `[0,1]`, `boxToPixels` produz um retângulo contido na área de conteúdo do vídeo calculada por `videoContentRect`, e essa área mantém a proporção do vídeo e está contida no contêiner.

**Validates: Requirements 7.5**

### Property 14: Consulta temporal sem estado

*Para qualquer* conjunto de Detecções e instante `t`, `activeAt` retorna apenas Detecções com `0 ≤ t − tempo ≤ tolerância`, retorna vazio quando não há nenhuma e independe de consultas anteriores (resultado igual após qualquer sequência de seeks). A suavização retorna posições entre as amostras anterior e seguinte.

**Validates: Requirements 7.6, 7.7, 7.8**

### Property 15: Escolha do ator de maior destaque

*Para qualquer* conjunto de Detecções ativas sem ator em destaque anterior, o Seletor_Destaque escolhe o `recognized` com confiança ≥ mínima e maior área de caixa, e retorna nenhum ator quando não há elegíveis.

**Validates: Requirements 8.2, 8.5**

### Property 16: Histerese do destaque

*Para qualquer* sequência temporal de Detecções, o ator em destaque permanece enquanto estiver presente ou ausente por no máximo 1500 ms, e só é substituído por outro ator presente após esse outro ser o de maior destaque continuamente por pelo menos 800 ms.

**Validates: Requirements 8.3, 8.4**

### Property 17: Galeria sem duplicidade

*Para qualquer* sequência de atores observados, a Galeria contém exatamente um item por `celebrityId` distinto observado, na ordem da primeira aparição, mantém todos os itens, `count()` é igual ao número de ids distintos e `highlighted` é verdadeiro somente para um id já presente.

**Validates: Requirements 9.1, 9.2, 9.3, 9.5**
