# Requirements Document

## Introduction

O projeto **Amazon-Rekognition-Video** (título da interface: "AI Movie Recognition – Amazon Rekognition") é uma aplicação web serverless que demonstra, na prática, o Amazon Rekognition Video. O usuário envia um vídeo MP4 (H.264), o backend executa de forma assíncrona o Celebrity Recognition e o Face Detection, correlaciona os resultados e grava um JSON completo no S3. A interface então reproduz o vídeo com retângulos verdes (rostos reconhecidos, com nome) e vermelhos (rostos não identificados), apresenta a ficha do ator em cena e uma galeria dos atores já identificados.

A região é us-east-1. Os serviços usados são Amazon Rekognition, S3, CloudFront, API Gateway (HTTP API), Lambda (Python/Boto3), DynamoDB, SNS, IAM e CloudWatch. Não há login, Cognito, EC2, ECS, RDS, SageMaker, Bedrock, Kinesis, CloudFormation, Terraform nem CDK. A implantação é manual pelo console da AWS. Nenhum recurso é provisionado automaticamente.

## Glossary

- **Frontend**: aplicação HTML5, CSS3 e JavaScript puro, servida pelo CloudFront.
- **API_Backend**: função Lambda atrás do API Gateway HTTP API que atende as rotas da aplicação, sem receber o conteúdo dos vídeos.
- **Lambda_Validadora**: função Lambda acionada pelo evento do S3 no prefixo `uploads/`, que valida o vídeo e inicia as análises.
- **Lambda_Resultados**: função Lambda assinante do Topico_SNS, que coleta os resultados paginados do Rekognition e grava o JSON.
- **Correlacionador**: módulo Python que combina os registros de Celebrity Recognition e Face Detection.
- **Rekognition**: Amazon Rekognition Video.
- **Bucket_Frontend**: bucket S3 privado com os arquivos estáticos.
- **Bucket_Processamento**: bucket S3 privado com os prefixos `uploads/`, `results/` e `portraits/`.
- **Tabela_Status**: tabela DynamoDB com o status e os metadados de cada vídeo e o item de configuração global.
- **Topico_SNS**: tópico SNS que recebe as notificações de conclusão do Rekognition.
- **CloudFront**: distribuição Amazon CloudFront com Origin Access Control para o Bucket_Frontend.
- **Player**: componente do Frontend com o elemento de vídeo e a camada de marcações.
- **Ficha_Ator**: painel do Frontend com foto, nome, confiança e status do ator em destaque.
- **Galeria**: lista do Frontend com os atores distintos já reconhecidos.
- **Biblioteca**: lista do Frontend com os vídeos já enviados e seus status.
- **Seletor_Destaque**: módulo JavaScript que escolhe o ator em destaque com histerese.
- **videoId**: identificador único (UUID v4 sem hífens) de um vídeo.
- **Detecção**: registro do JSON de resultados com instante em milissegundos, caixa normalizada e estado `recognized` ou `unidentified`.
- **IoU**: razão entre a interseção e a união de duas caixas delimitadoras.
- **Tolerância_Temporal**: diferença máxima em milissegundos para associar registros (padrão 500).
- **Confiança_Mínima**: limiar de confiança de celebridade (padrão 90).
- **Interruptor_Uploads**: atributo `uploadsEnabled` do item de configuração na Tabela_Status.
- **Coleção_Personalizada**: coleção do Rekognition com rostos de imagens autorizadas (fase opcional).

## Requirements

### Requirement 1: Upload direto de vídeo

**User Story:** Como usuário, quero enviar um vídeo do meu computador pela aplicação, para que ele seja analisado.

#### Acceptance Criteria

1. THE Frontend SHALL exibir o botão "Enviar vídeo" que abre o seletor de arquivos do computador.
2. WHEN o usuário seleciona um arquivo, THE Frontend SHALL validar extensão `.mp4`, tipo `video/mp4` e tamanho máximo configurado antes de solicitar autorização.
3. IF o arquivo selecionado não atende à validação local, THEN THE Frontend SHALL exibir mensagem de erro em português e não solicitar autorização de upload.
4. WHEN a validação local é aprovada, THE Frontend SHALL solicitar a autorização de upload ao API_Backend.
5. WHEN o API_Backend recebe a solicitação com o Interruptor_Uploads habilitado, THE API_Backend SHALL gerar um videoId e retornar um POST pré-assinado para a chave `uploads/{videoId}.mp4` com condição `content-length-range` e validade máxima de 15 minutos.
6. THE Frontend SHALL enviar o arquivo diretamente ao Bucket_Processamento usando o POST pré-assinado.
7. WHILE o envio está em andamento, THE Frontend SHALL exibir uma barra de progresso com o percentual enviado.
8. IF o envio falha ou é recusado pelo S3, THEN THE Frontend SHALL exibir mensagem de erro em português.
9. THE API_Backend SHALL receber apenas metadados de upload e nunca o conteúdo do vídeo.

### Requirement 2: Validação no backend

**User Story:** Como proprietário da conta, quero validar o vídeo antes de qualquer análise paga, para evitar custos com arquivos inválidos.

#### Acceptance Criteria

1. WHEN um objeto é criado no prefixo `uploads/` com sufixo `.mp4`, THE Bucket_Processamento SHALL acionar a Lambda_Validadora.
2. WHEN a Lambda_Validadora é acionada, THE Lambda_Validadora SHALL obter o tamanho real do objeto e compará-lo ao limite `MAX_FILE_BYTES`.
3. WHEN a Lambda_Validadora é acionada, THE Lambda_Validadora SHALL ler as estruturas do contêiner MP4 por leituras parciais e confirmar a presença de `ftyp` e de uma faixa de vídeo com codec `avc1` ou `avc3`.
4. WHEN a Lambda_Validadora é acionada, THE Lambda_Validadora SHALL obter a duração real a partir de `mvhd` e compará-la ao limite `MAX_DURATION_SECONDS` (padrão 120).
5. IF qualquer validação falha, THEN THE Lambda_Validadora SHALL registrar o status `REJECTED` com o motivo, remover o objeto enviado e não chamar o Rekognition.
6. IF o Interruptor_Uploads está desabilitado, THEN THE Lambda_Validadora SHALL registrar o status `REJECTED` com motivo `UPLOADS_DISABLED` e não chamar o Rekognition.

### Requirement 3: Início da análise com idempotência

**User Story:** Como proprietário da conta, quero que eventos repetidos não gerem cobranças duplicadas.

#### Acceptance Criteria

1. WHEN a validação é aprovada, THE Lambda_Validadora SHALL criar o registro do vídeo na Tabela_Status com escrita condicional `attribute_not_exists(videoId)` e status `VALIDATING`.
2. IF a escrita condicional falha porque o registro já existe, THEN THE Lambda_Validadora SHALL encerrar sem chamar o Rekognition.
3. WHEN o registro é criado, THE Lambda_Validadora SHALL chamar StartCelebrityRecognition com `ClientRequestToken` determinístico derivado do videoId, `NotificationChannel` e `JobTag` `celebrity`.
4. WHEN o registro é criado, THE Lambda_Validadora SHALL chamar StartFaceDetection com `ClientRequestToken` determinístico derivado do videoId, `NotificationChannel` e `JobTag` `face`.
5. WHEN as duas chamadas retornam, THE Lambda_Validadora SHALL gravar os JobIds e atualizar o status para `ANALYZING`.
6. IF uma chamada de início falha, THEN THE Lambda_Validadora SHALL registrar o status `FAILED` com a mensagem de erro.

### Requirement 4: Conclusão assíncrona e coleta de resultados

**User Story:** Como usuário, quero que o resultado completo fique disponível quando as análises terminarem.

#### Acceptance Criteria

1. WHEN o Topico_SNS entrega uma notificação, THE Lambda_Resultados SHALL extrair `JobId`, `Status` e `JobTag` e localizar o registro correspondente.
2. WHEN o status da notificação é `SUCCEEDED`, THE Lambda_Resultados SHALL marcar o respectivo job como concluído com atualização condicional.
3. IF o status da notificação é `FAILED`, THEN THE Lambda_Resultados SHALL registrar o status `FAILED` do vídeo.
4. WHEN os dois jobs estão concluídos, THE Lambda_Resultados SHALL assumir o processamento com atualização condicional para `PROCESSING_RESULTS`, de modo que apenas uma invocação prossiga.
5. WHILE a resposta do GetCelebrityRecognition ou do GetFaceDetection contém `NextToken`, THE Lambda_Resultados SHALL solicitar a página seguinte.
6. WHEN todas as páginas foram obtidas, THE Lambda_Resultados SHALL invocar o Correlacionador e gravar o JSON em `results/{videoId}.json`.
7. WHEN o JSON é gravado, THE Lambda_Resultados SHALL atualizar o status para `COMPLETED` com metadados de contagem e duração.
8. IF a notificação chega para um vídeo já `COMPLETED` ou em `PROCESSING_RESULTS`, THEN THE Lambda_Resultados SHALL ignorá-la sem chamar o Rekognition.
9. IF a coleta ou a gravação falha, THEN THE Lambda_Resultados SHALL reverter o status para `ANALYZING` e retornar erro para permitir nova tentativa.

### Requirement 5: Correlação entre rostos e celebridades

**User Story:** Como usuário, quero diferenciar rostos reconhecidos de rostos sem identificação.

#### Acceptance Criteria

1. WHEN o Correlacionador processa os resultados, THE Correlacionador SHALL associar um registro de celebridade a um rosto detectado somente se a diferença de tempo for menor ou igual à Tolerância_Temporal e o IoU for maior ou igual a 0,3.
2. THE Correlacionador SHALL associar cada registro de celebridade a no máximo um rosto e cada rosto a no máximo um registro de celebridade.
3. IF um rosto tem dois ou mais candidatos de celebridades distintas com IoU próximo (diferença menor que 0,1), THEN THE Correlacionador SHALL marcar o rosto como `unidentified`.
4. IF um rosto não tem registro de celebridade associado, THEN THE Correlacionador SHALL marcá-lo como `unidentified`.
5. IF a confiança da celebridade é menor que a Confiança_Mínima, THEN THE Correlacionador SHALL marcar o rosto como `unidentified`.
6. THE Correlacionador SHALL gravar a confiança do rosto e a confiança da celebridade em campos distintos e usar somente a segunda como confiança da identificação.
7. THE Correlacionador SHALL gerar o JSON com `version`, `videoId`, `durationMs`, `detections` ordenadas por instante e `actors` com um item por celebrityId distinto.

### Requirement 6: Armazenamento e acesso

**User Story:** Como proprietário, quero que os arquivos permaneçam privados e acessíveis apenas por URLs temporárias.

#### Acceptance Criteria

1. THE Bucket_Frontend SHALL permanecer privado com Block Public Access habilitado e acessível somente pelo CloudFront via Origin Access Control.
2. THE Bucket_Processamento SHALL permanecer privado com Block Public Access habilitado e conter os prefixos `uploads/`, `results/` e `portraits/`.
3. WHEN o Frontend solicita um vídeo com status `COMPLETED`, THE API_Backend SHALL retornar URLs GET pré-assinadas do vídeo e do JSON com validade máxima de 1 hora.
4. IF o Frontend solicita URLs de um vídeo cujo status não é `COMPLETED`, THEN THE API_Backend SHALL retornar o status sem URLs.
5. THE Bucket_Processamento SHALL configurar CORS para permitir GET e POST apenas da origem do CloudFront.
6. THE API_Backend SHALL configurar CORS apenas para a origem do CloudFront.
7. THE Bucket_Processamento SHALL configurar a notificação de eventos exclusivamente para o prefixo `uploads/`.

### Requirement 7: Player com marcações

**User Story:** Como usuário, quero ver retângulos sobre os rostos durante a reprodução.

#### Acceptance Criteria

1. THE Player SHALL oferecer reprodução, pausa, volume e barra de progresso.
2. WHILE o vídeo está em reprodução, THE Player SHALL atualizar as marcações a cada quadro exibido, usando `requestVideoFrameCallback` quando disponível e `requestAnimationFrame` caso contrário.
3. WHEN uma Detecção `recognized` está ativa, THE Player SHALL desenhar um retângulo verde com o nome da celebridade sobre ele.
4. WHEN uma Detecção `unidentified` está ativa, THE Player SHALL desenhar um retângulo vermelho com o rótulo "Não identificado".
5. THE Player SHALL converter caixas normalizadas para pixels considerando a área real do vídeo exibida, inclusive faixas laterais (letterbox).
6. THE Player SHALL considerar uma Detecção ativa por até a Tolerância_Temporal após seu instante e suavizar a posição entre amostras consecutivas.
7. WHEN o usuário altera a posição do vídeo, THE Player SHALL recalcular as marcações para o novo instante.
8. IF não há Detecção dentro da Tolerância_Temporal, THEN THE Player SHALL não desenhar marcações.
9. THE Frontend SHALL adaptar o layout a telas largas (duas colunas) e estreitas (uma coluna).

### Requirement 8: Ator em cena

**User Story:** Como usuário, quero ver a ficha do ator reconhecido no momento atual.

#### Acceptance Criteria

1. THE Ficha_Ator SHALL exibir foto grande, nome, percentual de confiança da identificação e status "Reconhecido" do ator em destaque.
2. WHEN há vários atores reconhecidos na cena, THE Seletor_Destaque SHALL escolher o de maior área de caixa entre os que atingem a Confiança_Mínima.
3. WHILE um ator está em destaque, THE Seletor_Destaque SHALL mantê-lo até que ele deixe de aparecer por mais de 1500 ms.
4. WHILE um ator está em destaque e presente na cena, THE Seletor_Destaque SHALL trocá-lo por outro ator somente se o outro for o de maior destaque de forma contínua por pelo menos 800 ms.
5. IF nenhum ator reconhecido está presente além do período de tolerância, THEN THE Ficha_Ator SHALL exibir a mensagem "Nenhum ator identificado neste momento".
6. THE Ficha_Ator SHALL obter a foto de `portraits/{celebrityId}.jpg` quando existir e, caso contrário, usar um recorte do rosto extraído do quadro do próprio vídeo.
7. THE Frontend SHALL exibir apenas nomes, confianças e fotos provenientes do JSON de resultados ou de arquivos autorizados.

### Requirement 9: Galeria de atores

**User Story:** Como usuário, quero acompanhar quem já foi identificado no vídeo.

#### Acceptance Criteria

1. WHEN um ator é reconhecido pela primeira vez durante a reprodução, THE Galeria SHALL adicioná-lo com foto menor e nome.
2. THE Galeria SHALL conter no máximo um item por celebrityId.
3. WHILE o mesmo vídeo está selecionado, THE Galeria SHALL manter os atores adicionados anteriormente, mesmo quando saem de cena ou o usuário retrocede o vídeo.
4. WHEN um ator já presente na Galeria volta a aparecer, THE Galeria SHALL destacar o respectivo item.
5. THE Galeria SHALL exibir o total de celebridades distintas identificadas.
6. WHEN o usuário seleciona outro vídeo, THE Galeria SHALL ser esvaziada.

### Requirement 10: Biblioteca de vídeos

**User Story:** Como usuário, quero reabrir vídeos processados sem pagar nova análise.

#### Acceptance Criteria

1. THE Biblioteca SHALL listar os vídeos registrados na Tabela_Status com nome do arquivo, data e status.
2. WHEN o usuário seleciona um vídeo `COMPLETED`, THE Frontend SHALL carregar o vídeo e o JSON existentes por URLs pré-assinadas e iniciar o Player sem chamar o Rekognition.
3. WHEN o usuário seleciona um vídeo cujo status não é `COMPLETED`, THE Frontend SHALL exibir o status e impedir a reprodução.
4. WHILE o vídeo selecionado está em `VALIDATING`, `ANALYZING` ou `PROCESSING_RESULTS`, THE Frontend SHALL consultar o status a cada 5 segundos.
5. WHEN o status muda para `COMPLETED`, THE Frontend SHALL liberar o vídeo para reprodução.
6. WHEN o vídeo está `COMPLETED`, THE Biblioteca SHALL exibir a lista de celebridades reconhecidas.
7. IF o status é `REJECTED` ou `FAILED`, THEN THE Frontend SHALL exibir o motivo em português.

### Requirement 11: Segurança e controle operacional

**User Story:** Como proprietário, quero controlar custo e exposição durante os testes pessoais.

#### Acceptance Criteria

1. THE Frontend SHALL operar sem credenciais AWS e sem autenticação de usuário.
2. THE API_Backend, a Lambda_Validadora e a Lambda_Resultados SHALL usar funções IAM distintas com permissões mínimas, delimitadas por ARN e prefixo.
3. IF o Interruptor_Uploads está desabilitado, THEN THE API_Backend SHALL responder HTTP 503 à solicitação de upload com mensagem em português.
4. THE API_Backend SHALL rejeitar solicitações com tipo de conteúdo diferente de `video/mp4` ou nome de arquivo ausente.
5. THE Frontend SHALL inserir nomes e textos vindos do JSON usando `textContent` e nunca `innerHTML`.
6. THE repositório SHALL conter `.gitignore` que exclui vídeos, resultados e arquivos de ambiente.
7. THE Lambda_Validadora, a Lambda_Resultados e o API_Backend SHALL gravar logs estruturados no CloudWatch com o videoId.

### Requirement 12: Interface visual

**User Story:** Como usuário, quero uma interface cinematográfica e profissional.

#### Acceptance Criteria

1. THE Frontend SHALL usar tema escuro com detalhes em laranja e elementos cinematográficos, seguindo a composição do mockup: Player à esquerda; Ficha_Ator e Galeria à direita.
2. THE Frontend SHALL exibir o título "AI Movie Recognition" e o subtítulo "Amazon Rekognition".
3. THE Frontend SHALL evitar o termo "laboratório" em interface, nomes de recursos e título.
4. THE Frontend SHALL usar somente HTML5, CSS3 e JavaScript sem frameworks e sem dependências de execução.

### Requirement 13: Documentação e entrega

**User Story:** Como proprietário, quero implantar manualmente seguindo documentação clara.

#### Acceptance Criteria

1. THE repositório Amazon-Rekognition-Video SHALL conter exatamente quatro documentos em português do Brasil: README.md, ARQUITETURA.md, IMPLANTACAO.md e TESTES.md.
2. THE README.md SHALL conter apresentação, objetivo, conceitos de visão computacional, serviços, funcionalidades, arquitetura resumida, fluxo e espaços para capturas de tela reais.
3. THE ARQUITETURA.md SHALL conter diagrama da arquitetura AWS, responsabilidades, fluxos de upload, processamento e reprodução, integrações, segurança e permissões IAM.
4. THE IMPLANTACAO.md SHALL descrever a implantação manual pelo console para S3, CloudFront com OAC, DynamoDB, IAM, SNS, Lambda, API Gateway, variáveis de ambiente e publicação do frontend, sem CloudFormation, Terraform ou CDK.
5. THE TESTES.md SHALL documentar detalhadamente os 11 testes: upload válido, bloqueio de arquivo inválido, processamento assíncrono, reconhecimento de celebridades, rostos não identificados, vários atores na mesma cena, atualização do ator em destaque, galeria sem duplicidade, reprodução sem nova análise, falhas e eventos repetidos, e validação de DynamoDB e CloudWatch.
6. THE repositório SHALL conter políticas IAM de referência em JSON para cada função Lambda, o papel de serviço do Rekognition e as políticas de bucket.
7. THE repositório SHALL usar apenas operações do Rekognition Video StartCelebrityRecognition, GetCelebrityRecognition, StartFaceDetection e GetFaceDetection na primeira versão, conforme a documentação oficial da AWS.
8. THE repositório SHALL ser entregue sem automação que provisione recursos na conta AWS.

### Requirement 14: Pesquisa facial em coleção personalizada (evolução opcional)

**User Story:** Como usuário, quero comparar o reconhecimento nativo com uma coleção própria de rostos autorizados.

#### Acceptance Criteria

1. WHERE o modo de pesquisa facial está habilitado, THE API_Backend SHALL permitir criar a Coleção_Personalizada com CreateCollection.
2. WHERE o modo de pesquisa facial está habilitado, THE API_Backend SHALL indexar imagens de `portraits/` com IndexFaces usando o nome da pessoa como `ExternalImageId`.
3. WHERE o modo de pesquisa facial está habilitado, WHEN o usuário solicita a pesquisa para um vídeo `COMPLETED`, THE Lambda_Validadora SHALL chamar StartFaceSearch com `ClientRequestToken` derivado do videoId.
4. WHERE o modo de pesquisa facial está habilitado, WHEN a notificação de conclusão chega, THE Lambda_Resultados SHALL coletar todas as páginas do GetFaceSearch e gravar `results/{videoId}.facesearch.json`.
5. WHERE o modo de pesquisa facial está habilitado, THE Frontend SHALL permitir alternar entre o resultado nativo e o da Coleção_Personalizada para o mesmo vídeo.
6. THE funcionalidade de pesquisa facial SHALL permanecer independente do Celebrity Recognition, sem alterar os arquivos de resultado nativos.
