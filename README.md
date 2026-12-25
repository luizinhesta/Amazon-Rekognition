# AI Movie Recognition: reconhecendo atores em vídeos com Amazon Rekognition

![Capa do projeto: Amazon Rekognition, reconhecimento facial em vídeos](imagens/capa-amazon-rekognition-v4.png)

Você envia um trailer de filme, espera alguns instantes e o site mostra, em cima do vídeo, quem aparece em cada cena. Rostos reconhecidos ganham um retângulo verde com o nome do ator. Rostos que a IA não consegue identificar ganham um retângulo vermelho. Ao lado, uma galeria vai juntando todos os atores encontrados.

![Demonstração do site em funcionamento: envio do vídeo, atores reconhecidos e galeria](imagens/amazon-rekognition-explicacao.gif)

Este projeto nasceu como um estudo prático de AWS. Aqui eu explico o que foi construído, por que cada serviço está ali e o que aprendi, em linguagem para quem está começando na nuvem.

![Visão geral da arquitetura didática do projeto](<imagens/imagem (1).png>)

## O que o sistema faz

1. Você escolhe um vídeo MP4 no navegador e clica em **Enviar vídeo**.
2. O sistema confere se o arquivo é válido: formato MP4, codec H.264, até 120 segundos e até 100 MiB.
3. O vídeo é analisado pelo **Amazon Rekognition Video**, um serviço de IA da AWS que enxerga rostos e reconhece celebridades.
4. O resultado é guardado em um arquivo JSON.
5. Você assiste ao vídeo com as marcações, vê a ficha do ator em cena e consulta a galeria.

A análise é feita **uma única vez**. Depois disso, abrir o vídeo de novo só lê o JSON salvo, sem pagar outra análise.

![Samuel L. Jackson reconhecido com 98,6% de confiança, e um rosto sem identificação marcado em vermelho](<imagens/imagem (26).png>)

## Dois conceitos de IA que você precisa conhecer

O Rekognition faz duas análises diferentes no mesmo vídeo, e o projeto combina as duas.

- **Detecção de rostos** (*Face Detection*): encontra todos os rostos, sem dizer de quem são. Para cada um, devolve a posição (uma caixa com valores de 0 a 1, relativos ao tamanho do quadro) e quão certo ele está de que aquilo é um rosto.
- **Reconhecimento de celebridades** (*Celebrity Recognition*): diz o nome de quem é famoso e o quanto tem certeza disso. Quem não é celebridade simplesmente não aparece nesta lista.

Para saber quem é quem em cada rosto, o código cruza as duas listas. Se a caixa de uma celebridade se sobrepõe o suficiente à caixa de um rosto (métrica chamada **IoU**, com mínimo de 0,3) e a confiança do nome é de pelo menos 90, o rosto vira "reconhecido". Todo o resto fica como "Não identificado".

Um detalhe importante: o serviço reconhece **a pessoa, não o personagem**. Em um trailer de Game of Thrones, ele diz "Peter Dinklage", não "Tyrion".

## Como as peças se encaixam

O projeto é **serverless**: não existe servidor para ligar, atualizar ou manter. Você sobe código e configurações, e a AWS executa só quando alguém usa. Você paga pelo uso, não pelo tempo ligado.

![Diagrama da arquitetura AWS](<imagens/imagem (2).png>)

Cada serviço tem uma função simples:

| Serviço | Para que serve aqui |
|---|---|
| **Route 53** | Cuida do endereço do site (DNS), por exemplo `rekognition-filmes.dev.inhesta.net`. |
| **CloudFront** | Entrega o site com HTTPS e rapidez. É a porta de entrada do navegador. |
| **S3 (frontend)** | Guarda os arquivos do site (HTML, CSS e JavaScript). O bucket é privado e só o CloudFront lê. |
| **S3 (processamento)** | Guarda os vídeos enviados (`uploads/`), os resultados (`results/`) e as fotos dos atores (`portraits/`). |
| **API Gateway** | Recebe as chamadas do site (`/config`, `/uploads`, `/videos`) e as repassa para a Lambda. |
| **Lambda** | Roda o código Python sob demanda. São três funções, explicadas abaixo. |
| **DynamoDB** | Banco de dados que guarda o status de cada vídeo (validando, analisando, concluído). |
| **SNS** | Serviço de avisos. O Rekognition o usa para dizer "terminei". |
| **Rekognition** | A IA que detecta rostos e reconhece celebridades. |
| **IAM** | Controla quem pode fazer o quê. Cada Lambda tem um papel com o mínimo de permissões. |
| **CloudWatch** | Guarda os logs de tudo, para investigar quando algo dá errado. |

### As três Lambdas

- **`arv-api`**: atende o site. Gera o formulário de upload, informa o status dos vídeos e entrega links temporários para o vídeo e o JSON.
- **`arv-validadora`**: acorda sozinha quando um vídeo chega no S3. Confere o arquivo e, se estiver tudo certo, pede as duas análises ao Rekognition.
- **`arv-resultados`**: acorda quando o Rekognition avisa que terminou. Busca os resultados, cruza rostos e celebridades e grava o JSON final.

## O caminho de um vídeo, passo a passo

1. **Upload direto ao S3.** O site pede à API um formulário assinado e envia o vídeo direto ao S3. O arquivo nunca passa pela API, o que evita limites de tamanho e custo desnecessário.
2. **Validação.** O S3 avisa a `arv-validadora` que chegou um arquivo novo. Ela confere o tamanho real, o formato MP4, o codec H.264 e a duração. Se algo estiver errado, o vídeo vira `REJECTED` e **nenhuma análise paga é iniciada**.
3. **Análise assíncrona.** Se o vídeo é válido, a função inicia duas análises no Rekognition e anota no DynamoDB o status `ANALYZING`. A análise de vídeo demora, então o sistema não fica esperando: ele segue em frente e é avisado depois.
4. **Aviso por SNS.** Quando cada análise termina, o Rekognition publica uma mensagem em um tópico SNS.
5. **Resultados.** A `arv-resultados` é acionada pelo SNS, lê todas as páginas de resultado, faz a correlação e grava `results/{videoId}.json` no S3. O status passa a `COMPLETED`.
6. **Reprodução.** O site consulta o status a cada 5 segundos. Quando está concluído, baixa o vídeo e o JSON por links temporários e desenha os retângulos sobre cada quadro.

Os estados possíveis de um vídeo são `VALIDATING`, `REJECTED`, `ANALYZING`, `PROCESSING_RESULTS`, `COMPLETED` e `FAILED`.

### Por que não ficou tudo em uma função só?

Separar em três Lambdas permite dar a cada uma **só as permissões de que precisa**. A API, por exemplo, pode gravar em `uploads/`, mas não pode chamar o Rekognition. Se uma delas tiver algum problema, o estrago é pequeno. Esse é o princípio do **menor privilégio**, uma das práticas mais importantes de segurança na AWS.

![Papel IAM da função API com permissões restritas](<imagens/imagem (14).png>)

## Cuidados com custo e repetição

O Rekognition Video cobra por minuto de vídeo analisado, e cada vídeo gera duas análises. Por isso o projeto tem algumas travas:

- O vídeo é validado **antes** de qualquer chamada paga.
- Existe um interruptor, o campo `uploadsEnabled` no item `CONFIG` do DynamoDB, que bloqueia novos envios sem precisar publicar nada de novo.
- Eventos repetidos (algo comum em sistemas baseados em eventos) não geram análises duplicadas. O sistema usa uma escrita condicional no DynamoDB e um `ClientRequestToken` fixo para cada vídeo.

## Resultado na prática

O teste principal usou um vídeo de 28,5 segundos. Foram reconhecidos 7 atores, com 58 detecções registradas e as 2 análises concluídas. Em outros trailers, a galeria chegou a 10 atores no trailer de Avengers: Doomsday e a 5 atores no de Game of Thrones.

![Galeria com 10 atores reconhecidos em um trailer](<imagens/imagem (27).png>)

![Peter Dinklage reconhecido, com os outros rostos da cena marcados como Não identificado](<imagens/imagem (30).png>)

Note como o sistema se comporta de forma honesta: quando a IA não tem certeza, ela não inventa um nome. O rosto fica vermelho e o campo "ator em cena" diz que ninguém foi identificado.

A biblioteca guarda todos os vídeos já processados. Clicar em um deles abre o resultado na hora, sem nova análise.

![Biblioteca de vídeos concluídos e lista de celebridades reconhecidas](<imagens/imagem (29).png>)

## O que aprendi

- **Pense em eventos.** Em vez de uma função esperando a outra, cada etapa dispara a próxima: S3 chama a Lambda, a Lambda chama o Rekognition, o Rekognition avisa por SNS. Cada pedaço é simples e pode falhar sem derrubar o resto.
- **Valide antes de gastar.** Checar o arquivo antes de chamar uma IA paga evita surpresa na fatura.
- **Confiança importa.** A confiança do rosto e a confiança do nome são coisas diferentes. Só a segunda diz se o nome está certo.
- **Nada de credenciais no navegador.** O site usa apenas links temporários gerados pelo backend. Os buckets são privados.
- **Permissões pequenas.** Começar com o mínimo e liberar o necessário dá mais trabalho no início, mas evita riscos depois.

## Documentação do projeto

Cada documento tem prints reais do console da AWS e do site funcionando.

| Documento | O que você encontra |
|---|---|
| [ARQUITETURA.md](ARQUITETURA.md) | Diagramas, responsabilidades de cada componente, fluxos, segurança e IAM. |
| [IMPLANTACAO.md](IMPLANTACAO.md) | Passo a passo manual pelo console da AWS, com imagens de cada recurso criado. |
| [TESTES.md](TESTES.md) | Testes automatizados e os 11 testes manuais, com capturas do resultado. |

A implantação é feita **manualmente pelo console**, sem CloudFormation, Terraform ou CDK. A ideia é entender cada peça antes de automatizar. A região usada é `us-east-1`.

## Estrutura do repositório

```
.
├── README.md, ARQUITETURA.md, IMPLANTACAO.md, TESTES.md
├── imagens/     Capturas de tela usadas na documentação
├── frontend/    HTML, CSS e JavaScript puro (sem login e sem credenciais AWS)
├── backend/     Python 3.12 com Boto3
│   ├── api/         Função arv-api
│   ├── validator/   Função arv-validadora (inclui leitor de MP4)
│   ├── results/     Função arv-resultados (coleta e correlação)
│   ├── common/      Código compartilhado
│   └── tests/       Testes com pytest e hypothesis
└── iam/         Políticas e configurações em JSON, para copiar no console
```

Os arquivos de `iam/` são apenas referência. Nenhum arquivo do repositório cria recursos sozinho na sua conta.

Para rodar os testes automatizados localmente:

```
pytest backend/tests
node --test frontend/tests
```

## Evolução opcional: busca em coleção própria

Existe um modo extra, desligado por padrão, que usa uma **coleção de rostos própria** (`CreateCollection`, `IndexFaces`, `StartFaceSearch`, `GetFaceSearch`) em vez da lista de celebridades do Rekognition. Ele permite reconhecer pessoas que você mesmo cadastrou, a partir de imagens em `portraits/`. Para ligar, defina `FACE_SEARCH_ENABLED=true` na função API. Os detalhes de configuração estão em [IMPLANTACAO.md](IMPLANTACAO.md) e o desenho em [ARQUITETURA.md](ARQUITETURA.md).

Esse modo gera uma terceira análise paga por vídeo, além do custo de indexar as imagens e de guardar os dados da coleção. Confira os preços atuais do Amazon Rekognition antes de ativar.

## Aviso

Use apenas vídeos e imagens que você tem autorização para processar. Os nomes, as confianças e as fotos exibidos vêm somente do JSON de resultados ou de arquivos autorizados.
