# TESTES.md

Roteiro de testes do **Amazon-Rekognition-Video** (título da interface: "AI Movie Recognition – Amazon Rekognition"). O documento tem duas partes:

1. **Testes automatizados** (propriedades e exemplos), executados localmente, sem tocar na conta AWS.
2. **Os 11 testes manuais de ponta a ponta**, executados no ambiente já implantado conforme o `IMPLANTACAO.md`.

Região usada em todos os testes: **us-east-1**.

---

## 1. Pré-requisitos

| Item | Detalhe |
|---|---|
| Ambiente implantado | S3, CloudFront, DynamoDB, SNS, Lambdas e API Gateway criados conforme `IMPLANTACAO.md`. |
| Interruptor de uploads | Item `videoId = "CONFIG"` na Tabela_Status com `uploadsEnabled = true`. |
| Navegador | Versão atual do Chrome, Edge ou Firefox, com o DevTools disponível (F12). |
| Vídeo de teste válido (V1) | MP4 com H.264 (`avc1`), até 120 s e dentro do limite `MAX_FILE_BYTES`, contendo ao menos uma celebridade conhecida e com direitos de uso garantidos. |
| Vídeo com pessoas desconhecidas (V2) | MP4 H.264 com rostos de pessoas que não são celebridades (por exemplo, você ou colegas autorizados). |
| Vídeo com várias celebridades (V3) | MP4 H.264 com duas ou mais celebridades na mesma cena. |
| Arquivos inválidos | Um `.mov`, um `.mp4` com codec HEVC/H.265, um `.mp4` com mais de 120 s, um arquivo `.txt` renomeado para `.mp4`, e um arquivo maior que `MAX_FILE_BYTES`. |
| AWS CLI (opcional) | Configurada com perfil de leitura para DynamoDB, S3 e CloudWatch Logs em us-east-1. |

Use somente vídeos e imagens que você tem autorização para processar. Não versione vídeos nem resultados (o `.gitignore` já exclui `*.mp4`, `*.mov` e `results/`).

> Custo: cada envio aprovado dispara duas análises pagas do Rekognition Video (Celebrity Recognition e Face Detection). Use vídeos curtos e desabilite `uploadsEnabled` ao terminar.

---

## 2. Testes automatizados

### 2.1 Backend (Python, `pytest` + `hypothesis`)

Comando (na raiz do repositório):

```powershell
python -m pip install pytest hypothesis
python -m pytest backend/tests -q
```

- **O que faz:** instala as dependências de desenvolvimento e executa os testes do backend. As Lambdas em produção não dependem delas.
- **Por que:** valida o parser MP4, as regras de validação, os tokens, a correlação, a paginação, o claim único e as rotas da API sem chamar a AWS.
- **Resultado esperado:** todos os testes aprovados (`passed`), nenhum `failed` ou `error`.

### 2.2 Frontend (JavaScript, `node:test` + `fast-check`)

Comando (na pasta `frontend`):

```powershell
cd frontend
npm install --save-dev fast-check
node --test tests
```

- **O que faz:** instala `fast-check` como dependência de desenvolvimento e executa os testes dos módulos puros (`geometry`, `timeline`, `spotlight`, `gallery`, `uploader` e, na evolução opcional, `facesearch`).
- **Por que:** valida conversão de coordenadas, consulta temporal, histerese, galeria e validação local de arquivo sem navegador.
- **Resultado esperado:** todos os testes aprovados, código de saída `0`.

### 2.3 Propriedades cobertas

| Propriedade | Assunto | Requisitos |
|---|---|---|
| 1 | Validação local de arquivo | 1.2 |
| 2 | Round trip do parser MP4 | 2.3, 2.4 |
| 3 | Decisão de validação | 2.2, 2.4 |
| 4 | Tokens determinísticos | 3.3, 3.4 |
| 5 | Eventos S3 repetidos não duplicam análises | 3.2 |
| 6 | Claim único de processamento | 4.4, 4.8 |
| 7 | Paginação completa | 4.5 |
| 8 | Restrições da associação | 5.1, 5.2, 5.4, 5.5 |
| 9 | Ambiguidade vira não identificado | 5.3 |
| 10 | Estrutura do JSON de resultados | 5.6, 5.7 |
| 11 | URLs apenas para vídeos concluídos | 6.3, 6.4 |
| 12 | Rejeição de solicitações inválidas | 1.5, 11.4 |
| 13 | Conversão de coordenadas | 7.5 |
| 14 | Consulta temporal sem estado | 7.6, 7.7, 7.8 |
| 15 | Escolha do ator de maior destaque | 8.2, 8.5 |
| 16 | Histerese do destaque | 8.3, 8.4 |
| 17 | Galeria sem duplicidade | 9.1, 9.2, 9.3, 9.5 |

Evolução opcional (pesquisa facial em coleção), em `backend/tests/test_facesearch.py` e `frontend/tests/facesearch.property.test.js`:

| Teste | Assunto | Requisitos |
|---|---|---|
| `test_facesearch.py` | Rotas `POST /videos/{id}/facesearch` (idempotência, `403`, `404`, `409`), `GET /config` com `faceSearchEnabled`, `GET /videos/{id}` com `faceSearchStatus` e `faceSearchUrl` (só com `COMPLETED`, validade ≤ 3600 s), paginação de `GetFaceSearch` e gravação do `facesearch.json` sem alterar o fluxo principal | 14.3, 14.4, 14.6 |
| `facesearch.property.test.js` | Conversão para o formato nativo: uma saída por detecção, `recognized` se a melhor similaridade for ≥ 80 e `unidentified` caso contrário, atores iguais aos `celebrityId` reconhecidos | 14.5 |

---

## 3. Preparação para os testes manuais

1. Abra a URL do CloudFront da aplicação.
2. Abra o DevTools (F12) nas abas **Console** e **Network** e mantenha-as visíveis.
3. Confirme que `GET /config` retorna `uploadsEnabled: true`, `maxBytes` e `maxDurationSeconds`.
4. Anote o `videoId` de cada vídeo enviado (aparece na resposta de `POST /uploads` e na Biblioteca). Ele é a chave para consultar DynamoDB, S3 e CloudWatch.

Consultas úteis (opcionais, no PowerShell com AWS CLI):

```powershell
# Lê o registro de um vídeo na Tabela_Status
aws dynamodb get-item --table-name <TABLE_NAME> --key '{\"videoId\":{\"S\":\"<videoId>\"}}' --region us-east-1

# Lista objetos do Bucket_Processamento
aws s3 ls s3://<BUCKET_PROC>/ --recursive --region us-east-1
```

- **O que fazem:** o primeiro mostra o status e os metadados do vídeo. O segundo mostra os objetos em `uploads/`, `results/` e `portraits/`.
- **Resultado esperado:** o status corresponde ao descrito em cada teste.

---

## 4. Os 11 testes manuais

Legenda de status do vídeo: `VALIDATING` → `ANALYZING` → `PROCESSING_RESULTS` → `COMPLETED`. Estados de erro: `REJECTED` e `FAILED`.

---

### Teste 1: Upload válido

**Objetivo:** confirmar que um MP4 H.264 dentro dos limites é enviado direto ao S3 e entra na análise.

**Requisitos:** 1.1 a 1.9, 2.1 a 2.4, 3.1 a 3.5, 6.2, 6.5, 6.7.

**Passos**

1. Abra a aplicação e confirme o botão "Enviar vídeo".
2. Clique em "Enviar vídeo" e selecione o vídeo V1.
3. No DevTools (Network), observe a chamada `POST /uploads` com o corpo `{filename, contentType, sizeBytes}`.
4. Observe a barra de progresso com o percentual enviado.
5. Observe o `POST` seguinte, feito diretamente ao domínio do S3 (não ao API Gateway).
6. Aguarde o vídeo aparecer na Biblioteca.

**Resultado esperado**

- `POST /uploads` responde `200` com `videoId`, `url`, `fields`, `maxBytes` e `expiresIn` (no máximo 900 s).
- O corpo do envio ao S3 contém o arquivo; o API Gateway não recebe o vídeo.
- A barra de progresso avança até 100 %.
- O S3 responde `204` (ou `201`) ao POST.
- O vídeo surge na Biblioteca com status `VALIDATING` e depois `ANALYZING`.

**Como validar**

- S3: existe o objeto `uploads/<videoId>.mp4` no Bucket_Processamento.
- DynamoDB: o item tem `status = ANALYZING`, `celebJobId` e `faceJobId` preenchidos.
- CloudWatch: o log da Lambda_Validadora mostra o `videoId`, a validação aprovada e as duas chamadas de início.
- Rekognition: não há necessidade de chamadas manuais; os dois JobIds no DynamoDB comprovam o início.

---


![Seletor de arquivos aberto no botão Enviar vídeo, com a biblioteca de vídeos já processados ao fundo](<imagens/imagem (23).png>)

*Figura: Seletor de arquivos aberto no botão Enviar vídeo, com a biblioteca de vídeos já processados ao fundo*

### Teste 2: Bloqueio de arquivo inválido

**Objetivo:** confirmar que arquivos inválidos são barrados no navegador e, quando chegam ao S3, são rejeitados no backend sem chamar o Rekognition.

**Requisitos:** 1.2, 1.3, 1.5, 2.2 a 2.6, 11.3, 11.4.

**Passos (parte A: validação local)**

1. Tente enviar um arquivo `.mov`.
2. Tente enviar um `.txt` renomeado para `.mp4` (o tipo MIME não será `video/mp4` em alguns navegadores) e um arquivo `.mp4` maior que `maxBytes`.
3. Observe o Network.

**Resultado esperado (A)**

- Mensagem de erro em português na interface.
- Nenhuma chamada a `POST /uploads` é feita.

**Passos (parte B: validação no backend)**

1. Envie um `.mp4` com codec HEVC/H.265.
2. Envie um `.mp4` com duração acima de 120 s.
3. Envie um arquivo com extensão e tipo `.mp4`, mas sem conteúdo MP4 válido (por exemplo, um texto renomeado e com o tipo forçado).
4. Para forçar o caso de tamanho, reduza temporariamente `MAX_FILE_BYTES` na Lambda_Validadora e envie V1; restaure o valor depois.

**Resultado esperado (B)**

- O vídeo aparece na Biblioteca como `REJECTED` com o motivo em português.
- Motivos internos esperados: `CODEC_NOT_H264`, `DURATION_EXCEEDED`, `NOT_MP4` e `FILE_TOO_LARGE`, respectivamente.
- O objeto `uploads/<videoId>.mp4` é removido do S3.

**Passos (parte C: interruptor)**

1. No DynamoDB, altere `uploadsEnabled` do item `CONFIG` para `false`.
2. Tente enviar V1 novamente.
3. Restaure `uploadsEnabled = true` ao final.

**Resultado esperado (C)**

- `POST /uploads` responde `503` com mensagem em português.
- Se o objeto já tiver chegado ao S3 antes da mudança, o registro fica `REJECTED` com motivo `UPLOADS_DISABLED`.

**Como validar**

- DynamoDB: `status = REJECTED` e `reason` com o motivo; sem `celebJobId` nem `faceJobId`.
- S3: sem objeto em `uploads/` para o `videoId` rejeitado.
- CloudWatch: o log da Lambda_Validadora registra a rejeição e não registra chamadas `Start*`.
- Envio de solicitação inválida direto à API (opcional, exige a URL da API):

```powershell
curl.exe -s -X POST "<API_URL>/uploads" -H "Content-Type: application/json" -d '{\"filename\":\"\",\"contentType\":\"video/quicktime\",\"sizeBytes\":10}'
```

  - **O que faz:** envia uma solicitação com nome vazio e tipo diferente de `video/mp4`.
  - **Resultado esperado:** resposta `400` com mensagem de erro.

---

### Teste 3: Processamento assíncrono

**Objetivo:** confirmar o fluxo S3 → Lambda_Validadora → Rekognition → SNS → Lambda_Resultados e a máquina de estados.

**Requisitos:** 3.5, 4.1 a 4.7, 10.4, 10.5.

**Passos**

1. Envie V1 (ou use o vídeo do Teste 1).
2. Mantenha o vídeo selecionado na Biblioteca e observe o status.
3. No Network, confirme `GET /videos/<videoId>` a cada 5 s.

**Resultado esperado**

- O status percorre `VALIDATING`, `ANALYZING`, `PROCESSING_RESULTS` e `COMPLETED` (algumas fases podem ser rápidas demais para serem vistas).
- O polling ocorre a cada 5 s e para quando o status sai dos estados intermediários.
- Ao chegar em `COMPLETED`, o vídeo é liberado para reprodução.
- Durante os estados intermediários, a reprodução fica bloqueada e o status é exibido.

**Como validar**

- DynamoDB: `celebDone = true`, `faceDone = true`, `status = COMPLETED`, com `durationMs`, `detectionCount`, `actorCount` e `resultsKey`.
- S3: existe `results/<videoId>.json`.
- CloudWatch (Lambda_Resultados): duas notificações SNS processadas (`celebrity` e `face`), uma única execução de coleta e gravação.
- SNS: o tópico tem o nome começando com `AmazonRekognition` e a Lambda_Resultados como assinante.

---

### Teste 4: Reconhecimento de celebridades

**Objetivo:** confirmar que celebridades presentes no vídeo são reconhecidas e exibidas com nome e confiança.

**Requisitos:** 5.1, 5.5, 5.6, 7.3, 8.1, 8.7, 10.6.

**Passos**

1. Selecione o vídeo V1 com status `COMPLETED`.
2. Reproduza até um instante em que a celebridade aparece.
3. Observe o Player e a Ficha_Ator.
4. Baixe o JSON (URL pré-assinada exibida no Network) e confira os campos.

**Resultado esperado**

- Retângulo **verde** sobre o rosto com o nome da celebridade.
- Ficha_Ator com foto grande, nome, percentual de confiança da identificação e status "Reconhecido".
- A Biblioteca exibe a lista de celebridades reconhecidas do vídeo.
- Somente nomes e confianças presentes no JSON aparecem na tela.

**Como validar**

- No JSON, uma Detecção `status = "recognized"` tem `celebrityId`, `name`, `identityConfidence` ≥ 90 e `faceConfidence` em campo separado.
- O percentual exibido na Ficha_Ator é igual a `identityConfidence` (e não a `faceConfidence`).
- `actors` tem um item por `celebrityId` distinto, com `firstMs`, `lastMs`, `bestBox` e `bestT`.
- Se existir `portraits/<celebrityId>.jpg`, a foto vem dele; caso contrário, é um recorte do quadro do vídeo em `bestT`.

---


![Samuel L. Jackson reconhecido (retângulo verde, confiança 98,6%) e outro rosto sem identificação (retângulo vermelho)](<imagens/imagem (26).png>)

*Figura: Samuel L. Jackson reconhecido (retângulo verde, confiança 98,6%) e outro rosto sem identificação (retângulo vermelho)*

![Ian McKellen reconhecido com confiança de 100%](<imagens/imagem (28).png>)

*Figura: Ian McKellen reconhecido com confiança de 100%*

### Teste 5: Rostos não identificados

**Objetivo:** confirmar que rostos detectados sem identificação confiável aparecem em vermelho.

**Requisitos:** 5.4, 5.5, 7.4.

**Passos**

1. Envie V2 e aguarde `COMPLETED`.
2. Reproduza o vídeo e observe os rostos.
3. Confira o JSON.

**Resultado esperado**

- Retângulo **vermelho** com o rótulo "Não identificado" sobre cada rosto sem celebridade associada.
- A Ficha_Ator exibe "Nenhum ator identificado neste momento".
- Rostos com celebridade abaixo de `MIN_CONFIDENCE` (90) também aparecem em vermelho.

**Como validar**

- No JSON, essas Detecções têm `status = "unidentified"` e `faceConfidence`, sem `celebrityId`, `name` ou `identityConfidence`.
- `actors` fica vazio quando o vídeo não tem celebridades reconhecidas.

---


![Cena de multidão com vários rostos marcados como Não identificado](<imagens/imagem (25).png>)

*Figura: Cena de multidão com vários rostos marcados como Não identificado*

![Rosto sem identificação em uma cena com dragão](<imagens/imagem (32).png>)

*Figura: Rosto sem identificação em uma cena com dragão*

### Teste 6: Vários atores na mesma cena

**Objetivo:** confirmar a correlação correta entre vários rostos e celebridades no mesmo instante e a escolha do ator em destaque pela maior caixa.

**Requisitos:** 5.1 a 5.3, 8.2.

**Passos**

1. Envie V3 e aguarde `COMPLETED`.
2. Reproduza até uma cena com duas ou mais celebridades.
3. Pause no quadro e observe os retângulos e nomes.
4. Observe qual ator aparece na Ficha_Ator.

**Resultado esperado**

- Um retângulo verde com o nome correto para cada celebridade reconhecida; nomes não se repetem em rostos diferentes no mesmo instante.
- Rostos ambíguos (candidatos de celebridades distintas com IoU muito próximo) aparecem em vermelho.
- A Ficha_Ator mostra o ator reconhecido de **maior área de caixa** com confiança ≥ 90.

**Como validar**

- No JSON, para um mesmo `t`, cada `celebrityId` aparece em no máximo uma Detecção `recognized`.
- Meça (visualmente ou pelas caixas no JSON) que o ator da ficha tem a maior `width × height` entre os reconhecidos naquele instante.

---


![Peter Dinklage em destaque, com vários rostos sem identificação na mesma cena](<imagens/imagem (30).png>)

*Figura: Peter Dinklage em destaque, com vários rostos sem identificação na mesma cena*

### Teste 7: Atualização do ator em destaque

**Objetivo:** confirmar a histerese do Seletor_Destaque (retenção de 1500 ms e desafio de 800 ms).

**Requisitos:** 8.3, 8.4, 8.5.

**Passos**

1. Com V3 selecionado, reproduza a cena em que o ator A está em destaque.
2. Retire A da cena (corte ou saída) e conte o tempo até a ficha mudar.
3. Em uma cena com A e B, onde B passa a ter a maior caixa, observe quando a ficha troca.
4. Use a barra de progresso para voltar e avançar (seek) entre cenas.

**Resultado esperado**

- A ficha de A permanece por até **1500 ms** após ele deixar de aparecer; depois exibe "Nenhum ator identificado neste momento" (ou passa a outro ator presente).
- Com A ainda presente, a ficha só troca para B depois de B ser o de maior destaque de forma contínua por **pelo menos 800 ms**.
- Nenhuma oscilação rápida entre atores a cada quadro.
- Ao fazer seek, as marcações e a ficha refletem o novo instante, sem restos do instante anterior.

**Como validar**

- Compare as janelas de tempo com o relógio do vídeo (pausando e avançando com as setas do teclado).
- Opcional: execute `node --test frontend/tests` e confirme as propriedades 15 e 16.

---


![Emilia Clarke em destaque e a galeria com cinco atores](<imagens/imagem (31).png>)

*Figura: Emilia Clarke em destaque e a galeria com cinco atores*

![Cena sem ator identificado: a ficha fica vazia e a galeria é mantida](<imagens/imagem (33).png>)

*Figura: Cena sem ator identificado: a ficha fica vazia e a galeria é mantida*

### Teste 8: Galeria sem duplicidade

**Objetivo:** confirmar que a Galeria lista cada ator uma única vez, mantém os itens ao retroceder e destaca ao reaparecer.

**Requisitos:** 9.1 a 9.6.

**Passos**

1. Selecione V3 e reproduza do início.
2. Observe a Galeria à medida que atores são reconhecidos pela primeira vez.
3. Deixe um ator sair de cena e voltar.
4. Retroceda o vídeo ao início.
5. Selecione outro vídeo na Biblioteca.

**Resultado esperado**

- Cada ator é adicionado **uma única vez**, com foto menor e nome, na ordem da primeira aparição.
- O total de celebridades distintas é exibido e confere com a quantidade de itens.
- Quando um ator já presente reaparece, o item correspondente é **destacado**.
- Ao retroceder o vídeo, os itens permanecem.
- Ao selecionar outro vídeo, a Galeria é esvaziada.

**Como validar**

- O total exibido é igual ao número de `celebrityId` distintos já observados e não ultrapassa o tamanho de `actors` no JSON.
- Nenhum `celebrityId` repetido na Galeria (inspecione o DOM no DevTools).

---


![Galeria com 10 atores distintos, sem repetição](<imagens/imagem (27).png>)

*Figura: Galeria com 10 atores distintos, sem repetição*

### Teste 9: Reprodução sem nova análise

**Objetivo:** confirmar que reabrir um vídeo concluído não chama o Rekognition nem gera custo.

**Requisitos:** 6.3, 6.4, 10.2, 10.3.

**Passos**

1. Recarregue a página (F5) com o DevTools aberto na aba Network.
2. Selecione um vídeo `COMPLETED` na Biblioteca.
3. Observe as chamadas de rede.
4. Selecione um vídeo em `ANALYZING` ou `REJECTED` (se houver).

**Resultado esperado**

- Para o vídeo `COMPLETED`: `GET /videos/<videoId>` retorna `videoUrl` e `resultsUrl` pré-assinadas (validade de até 3600 s); o vídeo e o JSON são baixados dessas URLs e o Player inicia.
- Nenhuma chamada a `POST /uploads` e nenhuma nova análise.
- Para vídeos não concluídos: o status (e o motivo, se `REJECTED` ou `FAILED`) é exibido em português e a reprodução fica bloqueada; a resposta da API não contém `videoUrl` nem `resultsUrl`.

**Como validar**

- CloudWatch (Lambda_Validadora): nenhuma nova invocação ou chamada `Start*` para esse `videoId` após a recarga.
- DynamoDB: `celebJobId` e `faceJobId` permanecem os mesmos e `updatedAt` não muda.
- Console do Rekognition ou CloudTrail (opcional): nenhum novo `StartCelebrityRecognition` ou `StartFaceDetection` no período.
- Os buckets continuam privados: abrir a URL do objeto sem assinatura retorna `AccessDenied`.

---


![Biblioteca com quatro vídeos concluídos e a lista de celebridades reconhecidas](<imagens/imagem (29).png>)

*Figura: Biblioteca com quatro vídeos concluídos e a lista de celebridades reconhecidas*

### Teste 10: Falhas e eventos repetidos

**Objetivo:** confirmar a idempotência e o tratamento de falhas (eventos S3 repetidos, notificações SNS repetidas ou fora de ordem, erros no processamento).

**Requisitos:** 3.2, 3.3, 3.4, 3.6, 4.3, 4.8, 4.9.

**Passos (parte A: evento S3 repetido)**

1. Com um vídeo já `ANALYZING` ou `COMPLETED`, reenvie o evento: no console da Lambda_Validadora, use **Test** com um evento S3 de exemplo apontando para `uploads/<videoId>.mp4` do mesmo vídeo. Se o objeto já foi removido ou o fluxo já concluiu, o evento só serve para checar o registro existente.
2. Repita o envio do mesmo evento duas ou três vezes.

**Resultado esperado (A)**

- A Lambda_Validadora encerra sem erro e **sem** novas chamadas `Start*`.
- O DynamoDB mantém os mesmos `celebJobId` e `faceJobId`.

**Passos (parte B: notificação SNS repetida)**

1. No console da Lambda_Resultados, use **Test** com uma mensagem SNS de um vídeo já `COMPLETED` (copie `JobId` e `JobTag` do DynamoDB, `Status = SUCCEEDED`).
2. Repita a execução.

**Resultado esperado (B)**

- A notificação é ignorada: nenhuma chamada ao Rekognition, nenhuma regravação de `results/<videoId>.json`.
- O status continua `COMPLETED`.

**Passos (parte C: falha do job)**

1. Envie um vídeo que o Rekognition não consiga processar (por exemplo, um MP4 com H.264 corrompido após o cabeçalho), ou simule uma notificação com `Status = FAILED` para um vídeo `ANALYZING` (somente em um vídeo de teste).

**Resultado esperado (C)**

- O vídeo fica `FAILED` e o motivo é exibido em português na interface.

**Passos (parte D: falha na coleta)**

1. Em um vídeo de teste em `ANALYZING` com os dois jobs concluídos, remova temporariamente a permissão `s3:PutObject` em `results/` da função da Lambda_Resultados e dispare a notificação.
2. Restaure a permissão e deixe o SNS reentregar (ou reexecute o teste).

**Resultado esperado (D)**

- Na falha, o status reverte para `ANALYZING` e a execução retorna erro.
- Após a restauração, a nova tentativa conclui com `COMPLETED` e um único `results/<videoId>.json`.

**Como validar**

- CloudWatch: nas partes A e B, os logs mostram o evento ignorado com o `videoId`; na parte D, aparece o erro seguido da nova tentativa bem-sucedida.
- DynamoDB: sem JobIds duplicados e sem regressão de `COMPLETED` para outro status.
- Os tokens `ClientRequestToken` determinísticos (propriedade 4) evitam jobs duplicados mesmo se `Start*` for repetido.

---

### Teste 11: Validação de DynamoDB e CloudWatch

**Objetivo:** confirmar que os registros de estado e os logs estruturados permitem auditar todo o fluxo.

**Requisitos:** 3.1, 3.5, 4.7, 11.2, 11.7, 13.6.

**Passos**

1. No console do DynamoDB, abra a Tabela_Status e consulte:
   - o item `CONFIG` (`uploadsEnabled`);
   - o item de um vídeo `COMPLETED`;
   - o item de um vídeo `REJECTED`.
2. No CloudWatch Logs, abra os grupos `/aws/lambda/<API>`, `/aws/lambda/<Validadora>` e `/aws/lambda/<Resultados>`.
3. Use o **Logs Insights** com a consulta abaixo para rastrear um vídeo:

```
fields @timestamp, @message
| filter @message like "<videoId>"
| sort @timestamp asc
```

   - **O que faz:** lista em ordem cronológica todas as linhas de log que mencionam o `videoId`.
   - **Resultado esperado:** sequência coerente de eventos nas três Lambdas.

4. Confira as funções IAM: cada Lambda usa uma função distinta, com permissões restritas ao seu bucket, prefixo, tabela e tópico (compare com os JSONs em `iam/`).

**Resultado esperado**

- Vídeo `COMPLETED`: `filename`, `sizeBytes`, `createdAt`, `updatedAt`, `celebJobId`, `faceJobId`, `celebDone = true`, `faceDone = true`, `durationMs`, `detectionCount`, `actorCount` e `resultsKey` preenchidos.
- Vídeo `REJECTED`: `reason` preenchido e sem JobIds.
- Logs em JSON de uma linha com `videoId`, `event` e `status`, sem dados sensíveis (sem credenciais, URLs pré-assinadas ou conteúdo do vídeo).
- Há logs das três Lambdas para o fluxo completo de um vídeo (API: `POST /uploads`; Validadora: validação e início; Resultados: claim, coleta e gravação).
- Os buckets Frontend e Processamento têm Block Public Access habilitado, CORS limitado à origem do CloudFront e a notificação de evento somente em `uploads/`, com sufixo `.mp4`.

**Como validar**

- Cada status do DynamoDB é coerente com a sequência de logs (por exemplo, `COMPLETED` só existe se houver o log de gravação do JSON).
- Nenhum erro inesperado (`ERROR` ou `Traceback`) nos logs de um fluxo bem-sucedido.
- Nenhuma função IAM compartilhada entre as três Lambdas; nenhum `*` em recursos que podem ser delimitados.

---


![Itens da tabela arv-status: três vídeos concluídos e o item CONFIG](<imagens/imagem (3).png>)

*Figura: Itens da tabela arv-status: três vídeos concluídos e o item CONFIG*

### Teste opcional 12: Alternador Nativo | Coleção

**Objetivo:** confirmar a pesquisa facial em coleção e o alternador no navegador. Só se aplica se a evolução opcional estiver ativa (seção 18 do `IMPLANTACAO.md`). Custa uma análise adicional por vídeo.

**Requisitos:** 14.1 a 14.6.

**Passos**

1. Com `FACE_SEARCH_ENABLED=true`, execute `POST /collection` e `POST /collection/index` (há retratos em `portraits/`).
2. Execute `POST /videos/<videoId>/facesearch` para um vídeo `COMPLETED` e aguarde `faceSearchStatus = COMPLETED` no DynamoDB.
3. Abra o vídeo no navegador. Confirme que o alternador **Nativo | Coleção** aparece acima do player.
4. Clique em **Coleção** e reproduza. Depois volte a **Nativo**.
5. Desative `FACE_SEARCH_ENABLED`, recarregue a página e abra o mesmo vídeo.

**Resultado esperado**

- `GET /videos/<videoId>` traz `faceSearchStatus: COMPLETED` e `faceSearchUrl`.
- No modo Coleção, rostos com match de similaridade ≥ 80 ficam verdes com o nome (ou o `celebrityId`) e os demais ficam vermelhos. O modo Nativo continua idêntico ao anterior.
- Com a pesquisa em andamento, falha ou não iniciada, o clique em Coleção mostra uma mensagem em português e mantém o modo Nativo.
- Com o recurso desligado, o alternador não aparece e as rotas novas respondem `403`.

**Como validar**

- S3: existe `results/<videoId>.facesearch.json` e o `results/<videoId>.json` não foi alterado.
- DynamoDB: `status = COMPLETED` intacto, com `faceSearchJobId`, `faceSearchStatus` e `faceSearchKey`.

---

## 5. Resumo para registro

Preencha ao concluir (os campos de captura de tela ficam a seu critério e não são versionados com vídeos):

| # | Teste | Resultado (OK/Falha) | Observações |
|---|---|---|---|
| 1 | Upload válido | | |
| 2 | Bloqueio de arquivo inválido | | |
| 3 | Processamento assíncrono | | |
| 4 | Reconhecimento de celebridades | | |
| 5 | Rostos não identificados | | |
| 6 | Vários atores na mesma cena | | |
| 7 | Atualização do ator em destaque | | |
| 8 | Galeria sem duplicidade | | |
| 9 | Reprodução sem nova análise | | |
| 10 | Falhas e eventos repetidos | | |
| 11 | Validação de DynamoDB e CloudWatch | | |
| 12 (opcional) | Alternador Nativo \| Coleção | | |

## 6. Encerramento

1. Defina `uploadsEnabled = false` no item `CONFIG` da Tabela_Status para evitar novos custos.
2. Remova do Bucket_Processamento os vídeos de teste que não forem mais necessários.
3. Restaure qualquer valor temporário alterado durante os testes (`MAX_FILE_BYTES` e permissões IAM).
