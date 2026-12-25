<p align="center">
  <img src="assets/brand/startin-banner.svg" alt="startIN. Intelligence in Motion." width="100%">
</p>

<p align="center">
  <strong>Uma plataforma que roda no seu servidor, em que agentes de IA planejam e fazem o trabalho e as pessoas decidem no que eles podem mexer.</strong>
</p>

<div align="center">

[![CI](https://github.com/kauand3v/startIN/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kauand3v/startIN/actions/workflows/ci.yml)
[![Status: pré-alfa](assets/badges/status.pt-BR.svg)](docs/roadmap.md)
[![Python 3.11 e 3.12](assets/badges/python.svg)](backend/pyproject.toml)
[![Next.js 16](assets/badges/nextjs.svg)](frontend/package.json)
[![Licença: MIT](assets/badges/license.pt-BR.svg)](LICENSE)
[![Documentação](assets/badges/docs.pt-BR.svg)](docs/README.md)
[![Política de segurança](assets/badges/security.pt-BR.svg)](SECURITY.md)

[Início rápido](#início-rápido) &nbsp; [Documentação](docs/README.md) &nbsp; [API](docs/api-reference.md) &nbsp; [Roadmap](docs/roadmap.md) &nbsp; [Histórico](CHANGELOG.md) &nbsp; [English](README.md)

</div>

Dê um objetivo ao startIN. O Planner divide esse objetivo em tarefas, agentes especializados trabalham nelas ao mesmo tempo e o Reviewer compara o resultado com o que você pediu. Os agentes citam a página dos seus documentos. Quando um deles quer alterar algo em outro sistema, a ação para e espera por uma pessoa.

> [!IMPORTANT]
> **O startIN está em pré-alfa.** O que está descrito aqui está na `main` e é coberto por testes automatizados que usam um modelo simulado ([detalhes](#o-que-foi-testado-e-como)). Ainda não há versão publicada, e nenhuma implantação em produção está documentada. O trabalho com os agentes é feito na interface web, pela API ou pelo Slack.

## Veja funcionando

<p align="center">
  <a href="docs/screenshots.md"><img src="assets/screenshots/01-command-center.webp" alt="O Command Center do startIN: sete agentes como formas geométricas em torno de uma órbita, execuções recentes, aprovações pendentes e a barra onde se escreve um objetivo" width="100%"></a>
</p>

**Os agentes trabalham juntos em um objetivo.** O Planner divide o trabalho, e cada agente passa o seu resultado adiante. [Ver a gravação (MP4)](assets/animations/03-agent-task-delegation.mp4).

[![Imagem da gravação: o Planner passou uma tarefa ao Researcher no Command Center](assets/animations/03-agent-task-delegation.webp)](assets/animations/03-agent-task-delegation.mp4)

**Uma pessoa decide o que sai do startIN.** Uma ação que altera algo espera até que alguém leia exatamente o que será enviado.

![Gravação: uma pessoa abre uma ação retida, lê o que a ferramenta receberia e aprova](assets/animations/05-human-approval.gif)

**As respostas vêm dos seus documentos.** Cada trecho indica o documento e a página.

![Gravação: uma pergunta aos documentos devolve trechos com documento e página](assets/animations/07-knowledge-retrieval.gif)

São capturas da aplicação real, com um modelo local pequeno e uma empresa inventada. A espera pelo modelo aparece acelerada. Veja [todas as telas](docs/screenshots.md) e [as dez demonstrações](docs/demonstrations.md).

## Por que o startIN existe

Um modelo consegue escrever uma resposta convincente. O trabalho exige mais do que isso: várias etapas na ordem certa, fatos que alguém possa conferir, acesso a sistemas reais e uma pessoa que continue responsável pelo resultado.

O startIN é a camada entre os dois. Ele não treina modelos e não é uma janela de chat. Ele decide qual agente faz o quê, quais documentos cada um pode ler, quais ferramentas pode chamar e quais dessas chamadas precisam de um sim. Depois, guarda o registro.

## Principais capacidades

| | O que faz |
|---|---|
| **[Planejamento](docs/orchestration.md)** | Transforma um objetivo em tarefas com dependências, confere o plano e executa em paralelo o que é independente |
| **[Conhecimento](docs/knowledge-memory.md)** | Busca nos PDFs que você envia e cita arquivo, página e trecho |
| **[Ferramentas](docs/governance.md)** | Chama suas aplicações REST e o Slack, com endereços fixos e argumentos validados |
| **[Aprovação humana](docs/governance.md#human-approval)** | Segura as escritas até alguém aprovar, pela API ou pelo Slack. O run espera e continua depois da decisão |
| **[Governança dos agentes](docs/agent-governance.md)** | Dá a cada agente um responsável, limites e uma data de validade, e permite suspendê-lo na hora |
| **[Recuperação segura](docs/execution-recovery.md)** | Registra cada ação antes de enviá-la, para que uma nova tentativa, uma retomada ou um reinício não a repita |
| **[Escolha de modelos](docs/providers.md)** | Quatro provedores, uma sequência de modelos por agente, troca automática quando um falha |
| **[Tenants e papéis](docs/security.md)** | Separa dados, ferramentas e agentes de cada tenant, com quatro papéis para as chaves de API |
| **[Evidências](docs/execution-engine.md#observing-a-run)** | Guarda linha do tempo, tokens, custo e um log de auditoria em que só se acrescenta |
| **[Áudio e imagens](docs/multimodal.md)** | Transcreve áudio e entrega imagens a modelos que enxergam. **Parcial:** documentos como entrada de runs não começaram |

Tudo isso está na `main`.

### O que foi testado, e como

São três coisas diferentes, que não devem ser lidas como uma só:

| | O que cobre |
|---|---|
| **Testado com modelo simulado** | Os testes automatizados do CI, os testes de navegador do Control Center, que são rodados à mão e ainda não no CI, e os exemplos de API desta página. O código do startIN é o real. As respostas dos modelos, o Slack, as aplicações conectadas e o Docker da sandbox são simulados |
| **Testado em stacks Docker reais** | O CI constrói as imagens, inicia o backend de desenvolvimento e o stack de produção completo e confere inicialização, saúde, chaves, papéis, backup e restauração. **Nenhum agente roda ali e nenhum modelo é chamado** |
| **Ainda não testado** | Um run de agentes dentro de um stack Docker com um modelo real, que é o que o Início rápido faz. Contas reais dos quatro provedores, um workspace do Slack, fala para texto e a sandbox gVisor em um servidor. O Control Center em navegadores que não sejam o Chromium |

As telas e gravações vêm de um uso manual, fora do Docker, com o backend real e um modelo local pequeno. Elas mostram o produto funcionando. Não são um teste que se repete.

## Arquitetura multiagente

Os agentes nunca conversam entre si. O orquestrador entrega o resultado de uma tarefa às tarefas que dependem dela, então toda troca é registrada, limitada e verificada no caminho.

```mermaid
flowchart LR
    OBJ(["Objetivo"]) --> GUARD["Guardian"]:::guard
    GUARD --> PLAN["Planner"]:::core

    PLAN --> RES["Researcher"]:::agent
    PLAN --> ANA["Analyst"]:::agent
    PLAN --> DEV["Developer"]:::agent
    PLAN --> CRE["Creative"]:::agent
    PLAN --> BRO["Browser"]:::agent

    RES --> REV["Reviewer"]:::core
    ANA --> REV
    DEV --> REV
    CRE --> REV
    BRO --> REV
    REV --> OUT(["Resultado, fontes<br/>e veredito"])

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
```

Em todos os diagramas, verde-limão é um agente, coral é um controle que pode barrar algo e preto é o que executa.

## Ecossistema de agentes

| Agente | Para que serve |
|---|---|
| **Planner** | Decide quem faz o quê, e em que ordem |
| **Researcher** | Encontra fatos, inclusive nos seus documentos, e os cita |
| **Analyst** | Encontra padrões e riscos, e separa constatação de interpretação |
| **Developer** | Escreve, explica e revisa código. Nunca o executa |
| **Creative** | Rascunhos, resumos e relatórios |
| **Browser** | Lê páginas da web nos domínios que você permitir. Desligado até você informá-los |
| **Reviewer** | Compara o resultado com o objetivo, e o que foi citado com a fonte |
| **Guardian** | Regras, sem modelo por trás. Barra credenciais e os padrões que você proibir |

Cada agente pode usar um modelo próprio. Um arquivo opcional registra quem responde por cada agente, o que ele pode fazer e até quando. Ele limita os agentes que já existem: um agente novo ainda exige código. Mais em [Sistema de agentes](docs/agent-system.md) e em [Governança dos agentes](docs/agent-governance.md).

## Ciclo de execução

1. O **Guardian** confere o objetivo antes de qualquer modelo ser chamado.
2. O **Planner** escreve o plano. Agentes desconhecidos, dependências que não existem e ciclos são recusados.
3. Os **agentes** começam assim que as tarefas de que dependem deram certo. O Guardian confere cada saída antes que alguém a leia.
4. Os resultados são reunidos, e o **Reviewer** escreve um veredito. Um resultado que ele rejeita é entregue mesmo assim, com o veredito junto.
5. Você lê a saída com as fontes, o veredito, os tokens e o custo.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> planning
    planning --> running
    running --> waiting: precisa de uma pessoa
    waiting --> running: decidido
    running --> reviewing
    reviewing --> completed
    planning --> failed
    running --> failed
    waiting --> failed
    reviewing --> failed
    failed --> planning: retomar, como novo run
    completed --> [*]
```

Um run é assíncrono: a API responde `202` e você consulta até o resultado sair. Tempo, chamadas de ferramentas e tarefas em paralelo são limitados, e dá para definir um orçamento de tokens. Um run que falhou ou foi cancelado pode ser retomado sem pagar de novo pelas tarefas que deram certo.

> [!WARNING]
> O startIN não promete que uma ação aconteça exatamente uma vez em outro sistema. Ele não repete uma ação que foi feita. Se a conexão cair ou o servidor parar enquanto uma ação está sendo enviada, daqui não dá para saber se ela aconteceu. Nesse caso uma pessoa precisa conferir, a menos que você tenha declarado que o outro sistema reconhece pedidos repetidos. [O que é garantido](docs/execution-recovery.md#what-is-guaranteed).

## Governança e aprovação humana

Nada é permitido por padrão. Uma chamada de ferramenta passa por seis controles, e cada um só pode restringir o acesso:

1. O **agente** recebeu permissão para a ferramenta.
2. O **tenant** pode usá-la.
3. Os **argumentos** seguem o esquema dela.
4. O **Guardian** não encontra neles credencial nem padrão proibido.
5. Uma **pessoa** aprovou, se a chamada altera algo. É o padrão para toda escrita, e quem opera pode desligar por ferramenta.
6. O **endereço**, o método e o caminho são os que quem opera fixou.

A aprovação pendente mostra os argumentos exatos. Aprovar não derruba nenhum limite: todas as verificações rodam de novo naquele momento, e duas pessoas apertando o botão juntas enviam a chamada uma vez só. Se não der para saber se uma ação aprovada aconteceu, uma pessoa confere e [diz o que houve](docs/execution-recovery.md#settling-an-action-in-doubt). Se ninguém decidir em 24 horas, o pedido expira.

O run espera pela decisão e depois continua sozinho, com o resultado da ação ou com a recusa. Com `MEMORY_ENABLED`, ele também sobrevive a um reinício do backend. Um run em espera não ocupa a vaga de nenhum agente, e a espera não conta no limite de tempo dele. [Governança](docs/governance.md) traz o modelo completo, com os papéis e o log de auditoria.

## Conhecimento e memória

**Conhecimento** é o que você envia. O startIN lê o texto do PDF página por página, guarda os trechos no Qdrant e deixa o Researcher buscar nos do próprio tenant. As afirmações levam uma marca como `[S1]`, ligada ao arquivo, à página e ao trecho. PDFs digitalizados sem camada de texto não são aceitos.

**Memória** é o que já aconteceu. Uma conversa dá aos agentes as mensagens recentes, e os runs sobrevivem a uma reinicialização. Os agentes não aprendem com runs passados.

Os dois ficam desligados até você ligar. Veja [Conhecimento e memória](docs/knowledge-memory.md).

## Provedores compatíveis

| Provedor | Chat e ferramentas | Imagens | Embeddings | Fala para texto |
|---|:-:|:-:|:-:|:-:|
| **Ollama** (local) | ✓ | Listados | ✓ | – |
| **OpenAI** e servidores compatíveis | ✓ | ✓ | ✓ | ✓ |
| **Anthropic** | ✓ | ✓ | – | – |
| **Google Gemini** | ✓ | ✓ | – | – |

*Listados:* você informa quais modelos do Ollama enxergam imagens. Os adaptadores são [testados com respostas simuladas](#o-que-foi-testado-e-como), não com contas reais, então experimente o seu modelo antes de depender dele. Rotas, troca automática e preços estão em [Provedores](docs/providers.md).

## Control Center

A interface web faz o que os exemplos abaixo fazem com `curl`. Ela está em inglês e chama um run de *execution*.

| | |
|---|---|
| **Command Center** | Escreva um objetivo, veja os agentes trabalharem nele e decida o que está esperando. Três visões: Command, Immersive e Focus |
| **Executions, Orchestration, Agents** | O histórico, o plano como grafo ou linha do tempo, e o que cada agente faz e já fez. Um admin pode suspender um agente |
| **Governance** | Aprovações com os argumentos exatos, ações cujo resultado ninguém sabe, o que cada papel pode fazer e o log de auditoria |
| **Knowledge, Workspace** | Documentos, busca, conversas e imagens guardadas |
| **Integrations, System** | Provedores, ferramentas, serviços, limites, uso e custo |

**Ela mostra só o que o backend informa** e avisa quando algo não está disponível. Você entra com uma chave de API, que fica por 12 horas em um cookie criptografado, que os scripts da página não conseguem ler.

Durante um run ela consulta o backend a cada segundo, porque ainda não há um fluxo de eventos. Mostra os 100 runs mais recentes e não tem entrada por voz. [Frontend](docs/frontend.md) traz as páginas, a entrada e os limites.

## Arquitetura

Um processo de backend, três armazenamentos de dados e uma aplicação web separada. O seu navegador nunca chama o backend: quem chama é o servidor da própria aplicação web.

```mermaid
flowchart TB
    API["Clientes da API"]:::ext --> BE
    SLK["Slack"]:::ext --> BE
    WEB["Navegador"]:::ext --> CC["Control Center<br/>Next.js"]:::core --> BE

    subgraph BE["Backend do startIN, um processo FastAPI"]
        direction TB
        SEC["Chaves, papéis, tenants"]:::guard --> ORC["Orquestrador"]:::core
        ORC --> AGT["Agentes"]:::agent
        AGT --> TOOL["Ferramentas, Guardian,<br/>aprovações"]:::guard
        AGT --> KNOW["Conhecimento"]:::core
        AGT --> ROUTE["Roteador de modelos"]:::core
    end

    ORC --> SQL[("SQLite<br/>registro principal")]:::data
    KNOW --> QD[("Qdrant<br/>vetores")]:::data
    ROUTE --> RD[("Redis<br/>cache")]:::data
    ROUTE --> LLM["Provedores de modelos"]:::ext
    TOOL --> SYS["Suas aplicações, Slack,<br/>sandbox de código"]:::ext

    classDef core fill:#111214,stroke:#B7F36B,color:#E9E7DF
    classDef agent fill:#B7F36B,stroke:#111214,color:#111214
    classDef guard fill:#FF765E,stroke:#111214,color:#111214
    classDef data fill:#E9E7DF,stroke:#111214,color:#111214
    classDef ext fill:#7774E8,stroke:#111214,color:#111214
```

Um único processo mantém simples o agendamento, os limites e o cancelamento. Também significa um backend por banco de dados, sem escala horizontal por enquanto. [Arquitetura](docs/architecture.md) explica os componentes, os armazenamentos e os motivos.

## Tecnologia

| Camada | Feita com |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic v2, httpx |
| Dados | SQLite, Qdrant, Redis |
| Control Center | Next.js 16, React 19, TypeScript, Tailwind CSS |
| Isolamento | Sandbox gVisor para o código que os agentes pedem para executar. Exige um host preparado e uma permissão |
| Qualidade | pytest, Ruff, Vitest, Playwright, ESLint, GitHub Actions |
| Entrega | Docker Compose para desenvolvimento e produção |

Sem framework de agentes e sem SDK de provedor: a orquestração e os adaptadores fazem parte deste repositório.

## Início rápido

Você precisa do Docker com o Compose v2. Isto inicia tudo com um modelo local, que é um download de vários gigabytes. Para usar OpenAI, Anthropic ou Google, veja [Primeiros passos](docs/getting-started.md#2-start-it). As partes foram testadas uma a uma, mas [ainda não há registro do caminho inteiro com um modelo real](#o-que-foi-testado-e-como).

```bash
git clone https://github.com/kauand3v/startIN.git
cd startIN

# configuração: liga a API de runs e define uma chave
cp infrastructure/compose/.env.example infrastructure/compose/.env
export RUNS_API_KEY=$(openssl rand -hex 32)
sed -i.bak -e "s/^RUNS_API_ENABLED=.*/RUNS_API_ENABLED=true/" \
           -e "s/^RUNS_API_KEY=.*/RUNS_API_KEY=$RUNS_API_KEY/" infrastructure/compose/.env

# inicia, e baixa o modelo
alias dc="docker compose -f infrastructure/compose/docker-compose.yml --profile ollama"
dc up -d --build
dc exec ollama ollama pull llama3.1

# primeiro run
curl -X POST localhost:8000/api/v1/runs \
  -H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme" -H "Content-Type: application/json" \
  -d '{"objective": "Compare contratos de preço fixo e por hora para um projeto de seis meses."}'
```

Leia o resultado com o `id` da resposta:

```bash
curl localhost:8000/api/v1/runs/<id> -H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme"
```

Ou abra o Control Center em <http://localhost:3000>. Entre com o valor de `RUNS_API_KEY` e o workspace `acme`, e o run aparece em *Executions*. A API interativa fica em <http://localhost:8000/docs>. [Primeiros passos](docs/getting-started.md) continua com documentos, ferramentas, aprovações, chaves e a execução sem Docker.

## Configuração

Toda configuração é uma variável de ambiente. Estas são as primeiras a conhecer:

| Variável | O que decide |
|---|---|
| `DEFAULT_MODEL`, `FALLBACK_MODEL` | O modelo que os agentes usam, e o que tentar quando ele falha |
| `AUTH_MODE` | Uma chave única para desenvolvimento, ou chaves por tenant e papel |
| `TOOLS_CONFIG_PATH` | O arquivo com seus conectores, permissões e regras de aprovação |
| `RUN_MAX_TOKENS`, `RUN_TIMEOUT_SECONDS` | Quanto um run pode gastar |

As capacidades são ligadas uma a uma, e todas vêm desligadas.

### Dependências entre as chaves de recurso

```text
RUNS_API_ENABLED
├── MEMORY_ENABLED
├── KNOWLEDGE_ENABLED      (também precisa do Qdrant e de um modelo de embeddings)
├── TOOLS_ENABLED          (também precisa de um arquivo de ferramentas)
└── MULTIMODAL_ENABLED
    ├── VOICE_ENABLED      (também precisa de STT_MODEL)
    └── ATTACHMENTS_ENABLED
        └── IMAGE_INPUT_ENABLED
```

O backend se recusa a iniciar quando uma chave está ligada sem o que ela precisa. A lista completa, com os valores padrão, está em [Configuração](docs/configuration.md).

## Exemplos de uso

A chave fica em um lugar só para todos eles:

```bash
H=(-H "X-API-Key: $RUNS_API_KEY" -H "X-Tenant-ID: acme")
```

<details>
<summary><strong>Pergunte a um PDF e receba a página</strong></summary>

<br>

Precisa de `MEMORY_ENABLED` e `KNOWLEDGE_ENABLED`, e de um [modelo de embeddings](docs/knowledge-memory.md#embedding-models).

```bash
curl -X POST "localhost:8000/api/v1/knowledge/documents?filename=notice.pdf" "${H[@]}" \
  -H "Content-Type: application/pdf" --data-binary @notice.pdf

curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H "Content-Type: application/json" \
  -d '{"objective": "Qual é o prazo de entrega das propostas?"}'
```

O run concluído traz a resposta com `[S1]` no texto, e `citations` com o arquivo, a página e o trecho.

</details>

<details>
<summary><strong>Deixe um agente agir, com a sua aprovação</strong></summary>

<br>

Precisa de `TOOLS_ENABLED` e de um [arquivo de ferramentas](docs/governance.md#tools-and-where-they-come-from).

```bash
curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H "Content-Type: application/json" \
  -d '{"objective": "Adicione uma nota ao contato c42: ligar de volta na segunda-feira"}'

curl "localhost:8000/api/v1/approvals?status=pending" "${H[@]}"
curl -X POST localhost:8000/api/v1/approvals/<id da aprovação>/approve "${H[@]}"
```

Até lá, o run fica em `waiting`. A nota é gravada pelo último comando, e não antes dele, e o run segue até o resultado.

</details>

<details>
<summary><strong>Use um agente só, sem plano</strong></summary>

<br>

```bash
curl -X POST localhost:8000/api/v1/runs "${H[@]}" -H "Content-Type: application/json" \
  -d '{"objective": "Explique o que um circuit breaker faz em software.", "agent": "developer"}'
```

</details>

<details>
<summary><strong>Veja o que um run fez</strong></summary>

<br>

```bash
curl localhost:8000/api/v1/runs/<id>/trace "${H[@]}"
curl "localhost:8000/api/v1/usage?group_by=model" "${H[@]}"
curl localhost:8000/api/v1/audit "${H[@]}"
```

</details>

Todos os endpoints, com respostas capturadas, estão na [referência da API](docs/api-reference.md).

## Documentação

As páginas em `docs/` estão em inglês.

| Para | Leia |
|---|---|
| Rodar | [Primeiros passos](docs/getting-started.md), [Configuração](docs/configuration.md), [Implantação](docs/deployment.md) |
| Entender | [Arquitetura](docs/architecture.md), [Sistema de agentes](docs/agent-system.md), [Orquestração](docs/orchestration.md), [Motor de execução](docs/execution-engine.md) |
| Controlar | [Governança](docs/governance.md), [Governança dos agentes](docs/agent-governance.md), [Aprovações e recuperação](docs/execution-recovery.md), [Segurança](docs/security.md), [Provedores](docs/providers.md) |
| Construir | [Referência da API](docs/api-reference.md), [Conhecimento e memória](docs/knowledge-memory.md), [Frontend](docs/frontend.md) |
| Acompanhar | [Histórico de mudanças](CHANGELOG.md), [Roadmap](docs/roadmap.md), [Política de documentação](docs/DOCUMENTATION_MAINTENANCE.md) |

O [índice da documentação](docs/README.md) lista todas as páginas.

## Roadmap

| Estado | O quê |
|---|---|
| **Pronto** | Orquestração, conhecimento, memória, ferramentas, aprovações, agentes governados, runs que esperam uma pessoa e continuam, segurança, observabilidade, etapas de áudio e imagem, o Control Center |
| **Planejado** | Uma primeira versão, documentos como entrada de runs, streaming, PostgreSQL, mais conectores |
| **Bloqueado** | Vários backends, até o PostgreSQL estar no lugar |

O [roadmap](docs/roadmap.md) cobre cada área e diz quando cada marco conta como pronto. O que já mudou está no [histórico de mudanças](CHANGELOG.md).

## Como contribuir

Issues e pull requests são bem-vindos. [CONTRIBUTING.md](CONTRIBUTING.md) traz a preparação do ambiente, as verificações e o que uma mudança precisa ter. Abra uma issue antes de uma mudança grande. As contribuições entram sob a mesma [licença](LICENSE).

## Segurança

Não relate uma vulnerabilidade em uma issue pública. O repositório ainda não tem um canal privado para relatos, e o [SECURITY.md](SECURITY.md) explica o que fazer até ter. As proteções e as lacunas conhecidas estão em [Segurança](docs/security.md).

## Licença

O startIN Community Edition, que é o código deste repositório, é distribuído sob a [licença MIT](LICENSE). Copyright (c) 2026 Kauan Oliveira.

Dependências, imagens de contêiner e modelos mantêm as próprias licenças. O Llama 3.1, que o Início rápido baixa, segue a da Meta.
