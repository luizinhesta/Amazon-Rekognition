# Implementation Plan: Amazon-Rekognition-Video

## Overview

Implementação em Python 3.12 (Lambdas) e JavaScript puro (Frontend). Os testes de propriedade usam `hypothesis` (Python) e `fast-check` com `node:test` (JavaScript), apenas como dependências de desenvolvimento. Nenhum recurso AWS é provisionado pelo código. A implantação é manual conforme IMPLANTACAO.md.

## Tasks

- [x] 1. Estrutura do repositório e módulos comuns
  - Criar a árvore de diretórios (`frontend/`, `backend/`, `iam/`) e o `.gitignore` que exclui vídeos (`*.mp4`, `*.mov`), `results/`, `.env`, `node_modules/` e `__pycache__/`.
  - Criar `backend/common/config.py` (leitura das variáveis de ambiente com valores padrão), `log.py` (log JSON com `videoId`), `ddb.py` (helpers de leitura/escrita condicional, leitura do item `CONFIG`) e `tokens.py` (`token_for`).
  - _Requirements: 3.3, 3.4, 11.6, 11.7_

- [x] 2. Lambda_Validadora
  - [x] 2.1 Implementar `backend/validator/mp4.py` com `inspect(read_range, size)`
    - Percorrer caixas (`size`, `type`, tamanho de 64 bits), localizar `ftyp`, `moov/mvhd` (versões 0 e 1) e `stsd` da faixa de vídeo (`avc1`/`avc3`), inclusive com `moov` no fim do arquivo.
    - _Requirements: 2.3, 2.4_
  - [ ]* 2.2 Escrever teste de propriedade do round trip do parser MP4
    - **Property 2: Round trip do parser MP4**
    - **Validates: Requirements 2.3, 2.4**
  - [x] 2.3 Implementar `backend/validator/rules.py` com `validate(...)` e os motivos padronizados
    - _Requirements: 2.2, 2.4, 2.5_
  - [ ]* 2.4 Escrever teste de propriedade da decisão de validação
    - **Property 3: Decisão de validação**
    - **Validates: Requirements 2.2, 2.4**
  - [ ]* 2.5 Escrever teste de propriedade dos tokens determinísticos
    - **Property 4: Tokens determinísticos**
    - **Validates: Requirements 3.3, 3.4**
  - [x] 2.6 Implementar `backend/validator/handler.py`
    - Verificar o Interruptor_Uploads, tamanho (`head_object`), `inspect` por `Range`, regras, `put_item` condicional, `StartCelebrityRecognition` e `StartFaceDetection` com `ClientRequestToken`, `NotificationChannel` e `JobTag`, gravação dos JobIds e status; remover o objeto rejeitado; tratar falhas de início.
    - _Requirements: 2.1, 2.5, 2.6, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_
  - [ ]* 2.7 Escrever teste de propriedade de eventos repetidos com stubs de DynamoDB e Rekognition
    - **Property 5: Eventos S3 repetidos não duplicam análises**
    - **Validates: Requirements 3.2**

- [x] 3. Correlacionador
  - [x] 3.1 Implementar `backend/results/correlate.py` (IoU, candidatos, ambiguidade, atribuição gulosa um-para-um, confiança mínima, geração do JSON com `detections` e `actors`)
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_
  - [ ]* 3.2 Escrever teste de propriedade das restrições da associação
    - **Property 8: Restrições da associação**
    - **Validates: Requirements 5.1, 5.2, 5.4, 5.5**
  - [ ]* 3.3 Escrever teste de propriedade da ambiguidade
    - **Property 9: Ambiguidade vira não identificado**
    - **Validates: Requirements 5.3**
  - [ ]* 3.4 Escrever teste de propriedade da estrutura do JSON
    - **Property 10: Estrutura do JSON de resultados**
    - **Validates: Requirements 5.6, 5.7**

- [x] 4. Lambda_Resultados
  - [x] 4.1 Implementar `backend/results/collect.py` com `get_all` paginado para `GetCelebrityRecognition` e `GetFaceDetection` (`MaxResults=1000`)
    - _Requirements: 4.5_
  - [ ]* 4.2 Escrever teste de propriedade da paginação completa
    - **Property 7: Paginação completa**
    - **Validates: Requirements 4.5**
  - [x] 4.3 Implementar `backend/results/claim.py` com `apply_notification` e atualizações condicionais
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.8_
  - [ ]* 4.4 Escrever teste de propriedade do claim único com modelo de tabela em memória
    - **Property 6: Claim único de processamento**
    - **Validates: Requirements 4.4, 4.8**
  - [x] 4.5 Implementar `backend/results/handler.py`
    - Interpretar a mensagem SNS, aplicar o claim, coletar, correlacionar, gravar `results/{videoId}.json`, atualizar `COMPLETED` com metadados e reverter para `ANALYZING` em erro.
    - _Requirements: 4.1, 4.6, 4.7, 4.9_

- [x] 5. API_Backend
  - [x] 5.1 Implementar `backend/api/handler.py` com as rotas `POST /uploads`, `GET /videos`, `GET /videos/{videoId}` e `GET /config`
    - Incluir `validate_upload_request`, `generate_presigned_post` com `content-length-range` e validade de 15 minutos, `build_urls`, URLs de retratos existentes (`portraitUrls`), CORS e respostas 400/404/503.
    - _Requirements: 1.5, 1.9, 6.3, 6.4, 6.6, 8.6, 10.1, 11.3, 11.4_
  - [ ]* 5.2 Escrever teste de propriedade das URLs apenas para vídeos concluídos
    - **Property 11: URLs apenas para vídeos concluídos**
    - **Validates: Requirements 6.3, 6.4**
  - [ ]* 5.3 Escrever teste de propriedade da rejeição de solicitações inválidas
    - **Property 12: Rejeição de solicitações inválidas**
    - **Validates: Requirements 1.5, 11.4**

- [-] 6. Checkpoint do backend
  - Executar `pytest` em `backend/tests` e confirmar que todos os testes passam. Perguntar ao usuário em caso de dúvidas.

- [x] 7. Módulos puros do Frontend
  - [x] 7.1 Implementar `frontend/js/geometry.js` (`videoContentRect`, `boxToPixels`)
    - _Requirements: 7.5_
  - [ ]* 7.2 Escrever teste de propriedade da conversão de coordenadas
    - **Property 13: Conversão de coordenadas**
    - **Validates: Requirements 7.5**
  - [x] 7.3 Implementar `frontend/js/timeline.js` (`buildIndex`, `activeAt`, `smooth`)
    - _Requirements: 7.6, 7.7, 7.8_
  - [ ]* 7.4 Escrever teste de propriedade da consulta temporal
    - **Property 14: Consulta temporal sem estado**
    - **Validates: Requirements 7.6, 7.7, 7.8**
  - [x] 7.5 Implementar `frontend/js/spotlight.js` com histerese
    - _Requirements: 8.2, 8.3, 8.4, 8.5_
  - [ ]* 7.6 Escrever teste de propriedade da escolha do ator de maior destaque
    - **Property 15: Escolha do ator de maior destaque**
    - **Validates: Requirements 8.2, 8.5**
  - [ ]* 7.7 Escrever teste de propriedade da histerese
    - **Property 16: Histerese do destaque**
    - **Validates: Requirements 8.3, 8.4**
  - [x] 7.8 Implementar `frontend/js/gallery.js`
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6_
  - [ ]* 7.9 Escrever teste de propriedade da galeria sem duplicidade
    - **Property 17: Galeria sem duplicidade**
    - **Validates: Requirements 9.1, 9.2, 9.3, 9.5**
  - [x] 7.10 Implementar `frontend/js/uploader.js` (`validateFile` e envio com progresso)
    - _Requirements: 1.2, 1.3, 1.6, 1.7, 1.8_
  - [ ]* 7.11 Escrever teste de propriedade da validação local de arquivo
    - **Property 1: Validação local de arquivo**
    - **Validates: Requirements 1.2**

- [x] 8. Interface do Frontend
  - [x] 8.1 Criar `index.html`, `css/styles.css` e `config.js` com tema escuro e laranja, layout de duas colunas e responsivo, título "AI Movie Recognition" e subtítulo "Amazon Rekognition"
    - _Requirements: 1.1, 7.9, 12.1, 12.2, 12.3, 12.4_
  - [x] 8.2 Implementar `api.js` e `library.js` (lista, seleção, polling de 5 s, bloqueio e motivos de erro, lista de celebridades)
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7_
  - [x] 8.3 Implementar `portraits.js` (retrato autorizado ou recorte do quadro por `canvas`)
    - _Requirements: 8.6, 8.7_
  - [x] 8.4 Implementar `overlay.js` e `player.js` (canvas verde/vermelho, rótulos, atualização por quadro, seek, fallback de `requestAnimationFrame`)
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8_
  - [x] 8.5 Implementar `app.js` integrando upload, biblioteca, player, Ficha_Ator, Galeria e mensagem "Nenhum ator identificado neste momento", usando `textContent` para todo texto externo
    - _Requirements: 8.1, 8.5, 8.7, 9.4, 9.6, 11.1, 11.5_

- [-] 9. Checkpoint do Frontend
  - Executar `node --test frontend/tests` e confirmar que todos os testes passam. Perguntar ao usuário em caso de dúvidas.

- [x] 10. Políticas IAM de referência e configurações do console
  - Criar em `iam/` os JSONs: política e relação de confiança da API, da Validadora e da Resultados (ARNs e prefixos mínimos), papel de serviço do Rekognition para publicar no SNS, política do Bucket_Frontend para o CloudFront (OAC), CORS e notificação de evento do Bucket_Processamento (somente `uploads/`, sufixo `.mp4`), política de acesso do tópico SNS.
  - _Requirements: 6.1, 6.2, 6.5, 6.7, 11.2, 13.6_

- [ ] 11. Documentação em português do Brasil
  - [~] 11.1 Escrever `README.md`
    - _Requirements: 13.1, 13.2_
  - [~] 11.2 Escrever `ARQUITETURA.md` com diagrama Mermaid da arquitetura AWS, responsabilidades, fluxos, integrações, segurança e IAM
    - _Requirements: 13.1, 13.3_
  - [~] 11.3 Escrever `IMPLANTACAO.md` com o passo a passo manual pelo console, variáveis de ambiente, publicação do frontend e `uploadsEnabled`, sem IaC
    - _Requirements: 13.1, 13.4, 13.7, 13.8_
  - [~] 11.4 Escrever `TESTES.md` com os 11 testes detalhados
    - _Requirements: 13.1, 13.5_

- [ ]* 12. Evolução opcional: pesquisa facial em coleção personalizada
  - [ ]* 12.1 Adicionar rotas de `CreateCollection` e `IndexFaces` ao API_Backend, usando imagens de `portraits/`
    - _Requirements: 14.1, 14.2_
  - [ ]* 12.2 Adicionar `StartFaceSearch` (com `ClientRequestToken`) e a coleta de `GetFaceSearch` com paginação, gravando `results/{videoId}.facesearch.json` sem alterar o JSON nativo
    - _Requirements: 14.3, 14.4, 14.6_
  - [ ]* 12.3 Adicionar o alternador entre resultado nativo e coleção no Frontend e atualizar a documentação
    - _Requirements: 14.5_

- [~] 13. Checkpoint final
  - Confirmar que todos os testes passam, que existem somente os quatro documentos principais e que nenhum arquivo de provisionamento foi criado. Perguntar ao usuário em caso de dúvidas.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1", "2.3", "3.1", "4.1", "4.3", "5.1", "7.1", "7.3", "7.5", "7.8", "7.10", "10"] },
    { "id": 2, "tasks": ["2.2", "2.4", "2.5", "2.6", "3.2", "3.3", "3.4", "4.2", "4.4", "4.5", "5.2", "5.3", "7.2", "7.4", "7.6", "7.7", "7.9", "7.11", "8.1", "8.2", "8.3", "8.4"] },
    { "id": 3, "tasks": ["2.7", "8.5"] },
    { "id": 4, "tasks": ["6", "9"] },
    { "id": 5, "tasks": ["11.1", "11.2", "11.3", "11.4", "12.1", "12.2"] },
    { "id": 6, "tasks": ["12.3"] },
    { "id": 7, "tasks": ["13"] }
  ]
}
```
