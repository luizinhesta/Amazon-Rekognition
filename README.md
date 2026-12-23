# Amazon-Rekognition-Video

**AI Movie Recognition – Amazon Rekognition**

Aplicação web serverless que demonstra o Amazon Rekognition Video. O usuário envia um vídeo MP4 (H.264). O backend analisa o vídeo de forma assíncrona, correlaciona rostos e celebridades e grava um JSON completo no S3. A interface reproduz o vídeo com retângulos sobre os rostos, mostra a ficha do ator em cena e mantém uma galeria dos atores já identificados.

- Região: `us-east-1`.
- Sem login, sem Cognito e sem credenciais AWS no navegador.
- Sem CloudFormation, Terraform ou CDK. A implantação é manual pelo console da AWS.

## Documentação

O repositório tem exatamente quatro documentos:

| Documento | Conteúdo |
|---|---|
| [README.md](README.md) | Este documento: visão geral, conceitos e estrutura do repositório. |
| [ARQUITETURA.md](ARQUITETURA.md) | Diagrama AWS, responsabilidades, fluxos, integrações, segurança e IAM. |
| [IMPLANTACAO.md](IMPLANTACAO.md) | Passo a passo manual pelo console, variáveis de ambiente e publicação do frontend. |
| [TESTES.md](TESTES.md) | Os 11 testes detalhados, com resultado esperado e validação no DynamoDB e no CloudWatch. |

## Objetivo

Mostrar, com um caso prático, como o Amazon Rekognition Video identifica pessoas conhecidas em um vídeo e como separar rostos reconhecidos de rostos sem identificação, sem reprocessar o vídeo a cada reprodução.

## Conceitos de visão computacional

- **Detecção de rostos (Face Detection):** localiza rostos em cada instante do vídeo e retorna uma caixa delimitadora normalizada (valores de 0 a 1) e a confiança da detecção.
- **Reconhecimento de celebridades (Celebrity Recognition):** identifica celebridades conhecidas e retorna nome, `celebrityId`, caixa e confiança da identificação. Rostos que não são celebridades não aparecem nessa análise.
- **Caixa delimitadora (bounding box):** retângulo `left`, `top`, `width`, `height` relativo ao tamanho do quadro.
- **IoU (Intersection over Union):** razão entre a área de interseção e a área de união de duas caixas. A aplicação usa o IoU para decidir se uma celebridade e um rosto detectado são a mesma pessoa (mínimo de 0,3).
- **Confiança:** a confiança do rosto e a confiança da identificação são campos separados. Somente a segunda indica se o nome está correto (mínimo de 90).
- **Análise assíncrona:** o Rekognition Video processa o vídeo em jobs, avisa por SNS e entrega os resultados paginados por `NextToken`.

## Serviços utilizados

Amazon Rekognition Video, Amazon S3, Amazon CloudFront (com Origin Access Control), Amazon API Gateway (HTTP API), AWS Lambda (Python 3.12 e Boto3), Amazon DynamoDB, Amazon SNS, AWS IAM e Amazon CloudWatch.

Operações do Rekognition usadas na primeira versão: `StartCelebrityRecognition`, `GetCelebrityRecognition`, `StartFaceDetection` e `GetFaceDetection`.

## Funcionalidades

- Upload direto do navegador ao S3 por POST pré-assinado, com barra de progresso. O conteúdo do vídeo nunca passa pela API.
- Validação local (extensão, tipo e tamanho) e validação no backend (tamanho real, contêiner MP4, codec `avc1`/`avc3` e duração) antes de qualquer chamada paga ao Rekognition.
- Idempotência: escrita condicional no DynamoDB e `ClientRequestToken` determinístico evitam análises duplicadas em eventos repetidos.
- Correlação entre rostos e celebridades, com tratamento de ambiguidade.
- Player com retângulos verdes (reconhecido, com nome) e vermelhos ("Não identificado"), ajustados à área real do vídeo e atualizados a cada quadro.
- Ficha do ator em destaque, com histerese para evitar trocas bruscas.
- Galeria de atores distintos, sem duplicidade.
- Biblioteca de vídeos: reabre vídeos já processados por URLs pré-assinadas, sem nova análise.
- Interruptor de uploads (`uploadsEnabled` no item `CONFIG` do DynamoDB) para controlar custos sem novo deploy.

## Arquitetura resumida

```
Navegador -> CloudFront -> S3 (frontend)
Navegador -> API Gateway -> Lambda API -> DynamoDB
Navegador -> S3 (upload direto, uploads/{videoId}.mp4)
S3 (evento) -> Lambda Validadora -> Rekognition (Start*)
Rekognition -> SNS -> Lambda Resultados -> Rekognition (Get*) -> S3 (results/{videoId}.json)
```

O diagrama completo está em [ARQUITETURA.md](ARQUITETURA.md).

## Fluxo

1. O navegador valida o arquivo e pede ao `POST /uploads` um POST pré-assinado.
2. O navegador envia o MP4 direto ao Bucket_Processamento.
3. O evento do S3 aciona a Lambda_Validadora, que valida o vídeo e inicia as duas análises.
4. Ao terminar, o Rekognition publica no tópico SNS. A Lambda_Resultados coleta todas as páginas, correlaciona e grava `results/{videoId}.json`.
5. O vídeo passa a `COMPLETED`. O navegador consulta o status a cada 5 s, obtém URLs pré-assinadas (validade de até 1 hora) e reproduz o vídeo com as marcações.

Estados do vídeo: `VALIDATING`, `REJECTED`, `ANALYZING`, `PROCESSING_RESULTS`, `COMPLETED` e `FAILED`.

## Capturas de tela

Substitua os espaços abaixo por capturas reais após a implantação (salve os arquivos em `frontend/img/` ou anexe-os ao repositório).

| Tela | Captura |
|---|---|
| Visão geral com o player e as marcações | _(inserir captura real)_ |
| Ficha do ator em destaque | _(inserir captura real)_ |
| Galeria de atores | _(inserir captura real)_ |
| Biblioteca de vídeos e status | _(inserir captura real)_ |

## Estrutura do repositório

```
.
├── README.md             Visão geral (este documento)
├── ARQUITETURA.md        Arquitetura, fluxos, segurança e IAM
├── IMPLANTACAO.md        Implantação manual pelo console
├── TESTES.md             Os 11 testes
├── .gitignore            Exclui vídeos, results/, .env, node_modules/ e __pycache__/
├── frontend/             HTML5, CSS3 e JavaScript puro (sem dependências de execução)
│   ├── index.html
│   ├── config.js         apiBaseUrl, limites e parâmetros
│   ├── css/styles.css
│   ├── img/
│   ├── js/
│   │   ├── app.js        Integração da interface
│   │   ├── api.js        Chamadas às rotas da API
│   │   ├── uploader.js   Validação local e envio com progresso
│   │   ├── library.js    Biblioteca, seleção e polling de 5 s
│   │   ├── player.js     Player e ciclo de atualização por quadro
│   │   ├── overlay.js    Canvas com retângulos verdes e vermelhos
│   │   ├── geometry.js   Conversão de caixas normalizadas em pixels
│   │   ├── timeline.js   Consulta temporal e suavização
│   │   ├── spotlight.js  Escolha do ator em destaque com histerese
│   │   ├── gallery.js    Galeria sem duplicidade
│   │   ├── portraits.js  Foto autorizada ou recorte do quadro
│   │   └── facesearch.js Conversão do facesearch.json (modo Coleção, opcional)
│   └── tests/            node:test + fast-check (somente desenvolvimento)
├── backend/              Python 3.12, Boto3, sem dependências de terceiros em produção
│   ├── api/handler.py    POST /uploads, GET /videos, GET /videos/{videoId}, GET /config
│   │                     (opcionais: POST /collection, POST /collection/index, POST /videos/{videoId}/facesearch)
│   ├── validator/        handler.py, mp4.py (parser MP4), rules.py (regras e motivos)
│   ├── results/          handler.py, claim.py, collect.py, correlate.py
│   ├── common/           config.py, log.py, ddb.py, tokens.py
│   └── tests/            pytest + hypothesis (somente desenvolvimento)
└── iam/                  Políticas e configurações de referência em JSON
    ├── api-role-policy.json
    ├── validator-role-policy.json
    ├── results-role-policy.json
    ├── lambda-trust-policy.json
    ├── rekognition-service-role-policy.json
    ├── rekognition-service-role-trust.json
    ├── sns-topic-access-policy.json
    ├── frontend-bucket-policy.json
    ├── processing-bucket-cors.json
    └── processing-bucket-notification.json
```

Os arquivos em `iam/` são apenas referência para copiar no console. Nenhum arquivo do repositório provisiona recursos na conta AWS.

## Como começar

1. Leia [ARQUITETURA.md](ARQUITETURA.md) para entender os componentes.
2. Siga [IMPLANTACAO.md](IMPLANTACAO.md) para criar os recursos manualmente e publicar o frontend.
3. Execute os cenários de [TESTES.md](TESTES.md).

Para rodar os testes automatizados localmente (apenas desenvolvimento):

```
pytest backend/tests
node --test frontend/tests
```

## Evolução opcional

Pesquisa facial em coleção personalizada (`CreateCollection`, `IndexFaces`, `StartFaceSearch`, `GetFaceSearch`) com rostos de imagens autorizadas em `portraits/`. É **desligada por padrão** e não altera os resultados nativos: o JSON `results/{videoId}.json` e o status `COMPLETED` do fluxo principal continuam iguais.

**Como ativar:** defina `FACE_SEARCH_ENABLED=true` na API. Defina também `COLLECTION_ID` (padrão `amazon-rekognition-video-faces`), `SNS_TOPIC_ARN` e `REKOGNITION_ROLE_ARN` na API (a API passa a iniciar o job `StartFaceSearch`, que usa o mesmo tópico SNS e o mesmo papel de serviço do Rekognition da Lambda_Validadora). Com a variável vazia, as rotas abaixo respondem `403` e `GET /config` devolve `faceSearchEnabled: false`.

**Rotas novas da API:**

| Rota | O que faz |
|---|---|
| `POST /collection` | Cria a coleção (idempotente). |
| `POST /collection/index` | Indexa os retratos de `portraits/` (`ExternalImageId` = `celebrityId`). Corpo opcional `{"celebrityIds": [...]}`. Pula os já indexados. |
| `POST /videos/{videoId}/facesearch` | Inicia `StartFaceSearch` para um vídeo `COMPLETED` (`202`; repetir devolve `200` com o mesmo `jobId`). |
| `GET /videos/{videoId}` | Passa a incluir `faceSearchStatus` (`IN_PROGRESS`, `COMPLETED` ou `FAILED`) e, com `COMPLETED`, `faceSearchUrl` (URL pré-assinada de `results/{videoId}.facesearch.json`, validade de até 3600 s). |

**No navegador:** quando `GET /config` traz `faceSearchEnabled: true` e o vídeo está aberto, aparece o alternador **Nativo | Coleção** acima do player. O modo Coleção baixa o `facesearch.json` e o converte (`frontend/js/facesearch.js`) para o mesmo formato do modo nativo: a detecção é `recognized` se o melhor match tiver similaridade ≥ 80, senão `unidentified`. Overlay, destaque e galeria são reaproveitados. O modo Nativo não muda. O destaque e a galeria continuam exigindo confiança ≥ `minConfidence` (90), então matches com similaridade entre 80 e 90 aparecem como retângulo verde, mas não entram na ficha nem na galeria.

**Custo:** o `StartFaceSearch` é cobrado por minuto de vídeo analisado, além do `IndexFaces` por imagem e do armazenamento dos vetores faciais da coleção. Cada vídeo com pesquisa facial passa a gerar uma terceira análise paga. Confira os valores atuais na página de preços do Amazon Rekognition antes de ativar.

## Aviso

Use apenas vídeos e imagens que você tem autorização para processar. Os nomes, as confianças e as fotos exibidos vêm somente do JSON de resultados ou de arquivos autorizados.
