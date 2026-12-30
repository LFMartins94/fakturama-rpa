# Fakturama RPA

Automação RPA Desktop em Python para **cadastro, validação e auditoria de
produtos no ERP Fakturama2**, a partir de uma planilha Excel e uma pasta
de imagens, controlando a interface do aplicativo com UI Automation.

`Python 3.13` · `pywinauto` · `openpyxl` · `PyInstaller` · `pytest` · `Windows` · `MIT`

---

## Início rápido

**Usar o executável (sem instalar Python):**

1. Baixe `Fakturama-RPA-v1.0.1-windows-x64.zip` em
   [Releases](https://github.com/LFMartins94/fakturama-rpa/releases).
2. Extraia para uma pasta gravável (ex.: `C:\Fakturama-RPA`).
3. Dê dois cliques em `Fakturama-RPA.exe`.
4. Escolha **1. Validar planilha e imagens** para conferir planilha,
   imagens e instalação do Fakturama.
5. Escolha **3. Cadastrar produtos pendentes** para cadastrar (produtos
   já existentes no Fakturama são ignorados automaticamente).

**Usar pelo código-fonte:**

```bash
uv sync
uv run mentoria-automacao-erp --dry-run   # validação sem tocar no ERP
uv run mentoria-automacao-erp --full      # cadastra os pendentes
```

**Pré-requisito:** Fakturama2 instalado (interface em **inglês**), por
padrão em `C:\Program Files\Fakturama2`. Outro caminho pode ser
configurado no `config.toml` (ver [Configuração](#configuração-portátil)).

---

## Sumário

- [Problema de negócio](#problema-de-negócio)
- [Objetivo da automação](#objetivo-da-automação)
- [Demonstração visual](#demonstração-visual)
- [Funcionalidades](#funcionalidades)
- [Fluxo operacional](#fluxo-operacional)
- [Tecnologias utilizadas](#tecnologias-utilizadas)
- [Arquitetura do projeto](#arquitetura-do-projeto)
- [Baixar e utilizar o executável](#baixar-e-utilizar-o-executável)
- [Configuração portátil](#configuração-portátil)
- [Pré-requisitos do Fakturama](#pré-requisitos-do-fakturama)
- [Configuração da planilha e das imagens](#configuração-da-planilha-e-das-imagens)
- [Instalação e execução pelo código-fonte](#instalação-e-execução-pelo-código-fonte)
- [Comandos CLI](#comandos-cli)
- [Modo dry-run](#modo-dry-run)
- [Prevenção de duplicidades](#prevenção-de-duplicidades)
- [Tratamento de erros e recuperação](#tratamento-de-erros-e-recuperação)
- [Auditoria dos produtos cadastrados](#auditoria-dos-produtos-cadastrados)
- [Testes automatizados](#testes-automatizados)
- [Instruções para gerar o executável](#instruções-para-gerar-o-executável)
- [Limitações conhecidas](#limitações-conhecidas)
- [Licença](#licença)
- [Autor](#autor)
- [English summary](#english-summary)

---

## Problema de negócio

Cadastrar produtos manualmente no Fakturama2 exige preencher cerca de doze
campos por item (identificação, classificação, descrição, preço, custo,
estoque e imagem) diretamente na interface do ERP. Em lotes de dezenas ou
centenas de produtos, a tarefa é repetitiva, lenta, sujeita a erros de
digitação e difícil de auditar — além do risco de cadastrar o mesmo
produto duas vezes.

## Objetivo da automação

- Ler e validar os produtos de `Produtos.xlsx`.
- Associar cada produto à sua imagem em `Imagens Produtos/`.
- Preencher, anexar a imagem e salvar cada produto na interface do
  Fakturama2 de forma **idempotente**.
- Persistir o estado de execução para retomada segura e gerar relatório
  CSV por execução.
- Permitir **auditoria independente** dos campos gravados no banco do
  Fakturama, inclusive após reiniciar o aplicativo.

## Demonstração visual

O menu interativo do executável:

```text
====================================
          FAKTURAMA RPA
====================================

1. Validar planilha e imagens
2. Cadastrar um produto
3. Cadastrar produtos pendentes
4. Consultar resultados
5. Sair

Escolha uma opção:
```

Diagnóstico do ambiente (`--check`) executado a partir do pacote extraído:

```text
Ambiente:
  Pasta base:  C:\Fakturama-RPA
  Planilha:    C:\Fakturama-RPA\Produtos.xlsx (ok)
  Imagens:     C:\Fakturama-RPA\Imagens Produtos (ok)
  Fakturama:   C:\Program Files\Fakturama2\Fakturama.exe (ok)
  Banco:       C:\Program Files\Fakturama2\Database (ok)
Janela do Fakturama: aberta — Fakturama - C:\Program Files\Fakturama2
Verificação concluída com sucesso.
```

Elementos da interface do Fakturama usados pela automação (capturas de
referência dos seletores):

| Etapa | Captura | Etapa | Captura |
|---|---|---|---|
| Menu New > New product | ![New product](Imagens%20Fakturama/03-new_product.png) | Item Number | ![Item Number](Imagens%20Fakturama/04-item_number.png) |
| Name | ![Name](Imagens%20Fakturama/05-name_produto.png) | Category | ![Category](Imagens%20Fakturama/06-category_produto.png) |
| GTIN | ![GTIN](Imagens%20Fakturama/07-GTIN_produto.png) | Supplier | ![Supplier](Imagens%20Fakturama/08-supplier_produto.png) |
| Description | ![Description](Imagens%20Fakturama/09-description_produto.png) | Price (gross) | ![Price](Imagens%20Fakturama/10-preco_produto.png) |
| cost price (net) | ![Cost](Imagens%20Fakturama/11-custo_produto.png) | Stock | ![Stock](Imagens%20Fakturama/12-stock_produto.png) |
| Área da imagem | ![Select a Picture](Imagens%20Fakturama/13-select_picture.png) | Botão Save da toolbar | ![Save](Imagens%20Fakturama/14-save.png) |

## Funcionalidades

- **Validação da planilha**: colunas obrigatórias, campos obrigatórios,
  valores negativos, números inválidos e IDs duplicados.
- **Validação de imagens**: associação pelo nome do arquivo, detecção de
  imagens ausentes e órfãs.
- **Cadastro individual** (`--single ID`) e **em lote** (`--full`).
- **Retomada** (`--resume`) e **reprocessamento de falhas** (`--reprocess`).
- **Menu interativo** no executável, reutilizando o mesmo motor de execução.
- **CLI completa** preservada para integrações e execuções automatizadas.
- **Dry-run** sem abrir o Fakturama.
- **Prevenção de duplicidades** em quatro camadas, com reconciliação por
  conteúdo (inclui descrição em CLOB e SHA-256 da imagem) antes e depois
  de salvar.
- **Proteção de rascunhos e diálogos**: nada é fechado ou clicado sem
  autorização; conflitos interrompem o lote para revisão humana.
- **Diagnóstico de ambiente** (`--check`): caminhos, dependências e janela
  do Fakturama via UIA.
- **Logs** (`logs/execution.log`) e **relatórios CSV** por execução.
- **Estado persistente** atômico (`state/state.json`).
- **Auditoria independente** do banco do Fakturama (planilha × banco).
- **Ferramenta de recuperação** de valores numéricos (`tools/fix_product_numbers.py`).
- **Executável Windows standalone** com configuração por `config.toml`.

## Fluxo operacional

```mermaid
flowchart TD
    A[Produtos.xlsx + Imagens Produtos] --> B[Leitura e validação]
    B --> C[Estado persistente<br/>state/state.json]
    C --> D{Modo de execução}
    D -->|dry-run| R[Relatório CSV<br/>sem abrir o Fakturama]
    D -->|single / full / resume / reprocess| P{Preflight de<br/>segurança}
    P -->|rascunho/diálogo não autorizado| S[Parada de segurança<br/>NEEDS_REVIEW · exit 3]
    P -->|ok| E{Produto já existe<br/>no banco?}
    E -->|sim, campos conferem| F[ALREADY_EXISTS<br/>não reprocessa]
    E -->|sim, divergente ou duplicado| M
    E -->|não| G[Abrir editor no Fakturama]
    G --> H[Preencher campos<br/>texto e números]
    H --> I[Anexar imagem]
    I --> J[Salvar pela toolbar]
    J --> K{Confirmado e reconciliado<br/>no banco?}
    K -->|sim| L[SUCCESS]
    K -->|não| M[NEEDS_REVIEW<br/>reconciliação humana]
    L --> R
    F --> R
    M --> R
    S --> R
```

```mermaid
sequenceDiagram
    participant RPA as Fakturama RPA
    participant DB as Banco HSQLDB (leitura)
    participant UI as Fakturama (UI)

    RPA->>UI: preflight (rascunhos/diálogos)
    alt rascunho do usuário sem autorização
        UI-->>RPA: conflito → NEEDS_REVIEW (para o lote)
    end
    RPA->>DB: Item Number já existe?
    alt já existe e campos conferem (texto, números, imagem SHA-256)
        DB-->>RPA: sim
        RPA->>RPA: marca ALREADY_EXISTS e segue
    else já existe divergente/duplicado ou leitura indeterminada
        DB-->>RPA: divergência
        RPA->>RPA: NEEDS_REVIEW (não altera o ERP)
    else não existe
        DB-->>RPA: não
        RPA->>UI: descarta apenas rascunho próprio + New > New product
        RPA->>UI: preenche campos (números com digitação real + Tab)
        RPA->>UI: anexa imagem (Select a Picture)
        RPA->>UI: Save (toolbar)
        RPA->>DB: confirma existência e reconcilia campos (SHA-256)
        alt salvo e conferente
            DB-->>RPA: sim → SUCCESS
        else não confirmado ou divergente
            DB-->>RPA: não → NEEDS_REVIEW
        end
    end
```

## Tecnologias utilizadas

| Tecnologia | Versão | Uso |
|---|---|---|
| Python | 3.13+ | Linguagem da automação |
| [uv](https://docs.astral.sh/uv/) | 0.12+ | Gerenciamento de dependências e execução |
| pywinauto | 0.6.9 | Controle da UI do Fakturama (win32 + UIA) |
| pywin32 | 312 (transitivo) | API nativa do Windows |
| openpyxl | 3.1.5 | Leitura da planilha |
| PyInstaller | 6.22.3 (dev) | Empacotamento do executável Windows |
| pytest | 9.2.0 (dev) | Testes automatizados |
| HSQLDB (replay) | — | Leitura somente-leitura de `Database.script`/`.log`/`.lobs` com a stdlib |

## Arquitetura do projeto

```mermaid
flowchart LR
    subgraph Entrada
        X[Produtos.xlsx]
        IM[Imagens Produtos/]
    end
    subgraph Núcleo Python
        ER[excel_reader] --> VA[validators]
        IM --> MA[image_matcher]
        VA --> PR[registration<br/>prepare_records]
        MA --> PR
        ST[state<br/>StateStore] --> PR
        PR --> SEL[select_for_mode]
        SEL --> EXEC[process_record]
    end
    subgraph Adaptadores
        DB[fakturama_db<br/>replay HSQLDB] --> CT[fakturama_controller<br/>pywinauto]
        EXEC --> CT
        EXEC --> DB
    end
    EXEC --> ST
    EXEC --> RP[reporting<br/>CSV + resumo]
    subgraph Interfaces
        CLI[cli.py] --> EXEC
        MENU[menu.py] --> CLI
    end
```

Responsabilidades por módulo (`src/mentoria_automacao_erp/`):

| Módulo | Responsabilidade |
|---|---|
| `cli` | Argumentos, modos, diagnóstico (`--check`) e códigos de saída |
| `menu` | Menu interativo do executável (reusa `cli.execute`) |
| `config` | `config.toml`, resolução de caminhos (fonte/frozen), logging |
| `models` | Contratos de dados (`Product`, `ProductRecord`, `RunSummary`, `Status`) |
| `errors` | Erros com a etapa (`stage`), erros de segurança (`UserDraftConflictError`, `UnexpectedDialogError`) e `ConfigError` |
| `excel_reader` | Leitura e normalização da planilha |
| `validators` | Regras de validação da planilha |
| `image_matcher` | Associação produto ↔ imagem |
| `fakturama_db` | Replay somente-leitura do HSQLDB (produtos, categorias, LOBs: CLOB/BLOB com SHA-256) |
| `reconciliation` | Comparação campo a campo planilha × banco (texto, números, descrição, hash da imagem, duplicidade) |
| `fakturama_controller` | Automação da interface (preflight de rascunhos/diálogos, editor, campos, imagem, save) |
| `registration` | Orquestração do fluxo, reconciliação e máquina de estados |
| `state` | Persistência atômica do estado por produto |
| `reporting` | Relatório CSV e resumo da execução |

### Etapas da interface por produto

1. **Preflight de segurança** — antes de cada produto, rascunhos abertos no
   Fakturama que não foram criados pelo robô e diálogos desconhecidos
   disparam `NEEDS_REVIEW` e **interrompem o lote** (exit 3); nada é
   fechado ou clicado sem autorização.
2. **Pré-checagem reconciliada** — consulta o banco (somente leitura) e
   compara todos os campos; existente conferente vira `ALREADY_EXISTS`;
   divergente, duplicado ou leitura indeterminada vira `NEEDS_REVIEW`.
3. **Abrir editor** — descarta rascunho próprio, `New -> New product`,
   confirma `Item Number` vazio.
4. **Preencher campos** — textos e números (preço, custo, estoque).
5. **Anexar imagem** — diálogo *Select a Picture*.
6. **Salvar** — botão **Save** da toolbar (UIA `Save the current contents`);
   apenas o diálogo conhecido `Save Parts` é tratado autonomamente.
7. **Confirmação** — pós-verificação no banco com reconciliação completa
   (`SUCCESS` somente com 1 registro e zero divergências; senão
   `NEEDS_REVIEW`).
8. **Limpeza** — descarte de rascunho próprio remanescente.

### Estrutura de pastas do repositório

```text
.
├── config.toml                # Configuração padrão (também distribuída no ZIP)
├── Produtos.xlsx              # Planilha de entrada (dados de exemplo)
├── Imagens Produtos/          # Imagens dos produtos
├── Imagens Fakturama/         # Capturas de referência da UI
├── docs/
│   └── releases/              # Notas de versão (v1.0.0, v1.0.1)
├── packaging/
│   ├── Fakturama-RPA.spec     # Spec reproduzível do PyInstaller
│   ├── exe_entry.py           # Ponto de entrada do executável
│   └── LEIA-ME.txt            # Guia rápido distribuído no ZIP
├── src/mentoria_automacao_erp/
│   ├── __init__.py  __main__.py
│   ├── cli.py  menu.py  config.py
│   ├── models.py  errors.py
│   ├── excel_reader.py  validators.py  image_matcher.py
│   ├── fakturama_db.py  fakturama_controller.py  reconciliation.py
│   ├── registration.py  state.py  reporting.py
├── tests/                     # 192 testes (pytest)
├── tools/
│   ├── audit_products.py      # Auditoria planilha × banco
│   ├── fix_product_numbers.py # Recuperação de valores numéricos
│   └── build_release.py       # Gera exe + ZIP + SHA-256
├── pyproject.toml  uv.lock  .python-version
├── LICENSE  README.md  .gitignore
└── (logs/  reports/  state/   # gerados em runtime, não versionados)
```

## Baixar e utilizar o executável

1. Acesse [Releases](https://github.com/LFMartins94/fakturama-rpa/releases)
   e baixe `Fakturama-RPA-v1.0.1-windows-x64.zip` e o arquivo `.sha256`.
2. Verifique a integridade (PowerShell):

   ```powershell
   Get-FileHash .\Fakturama-RPA-v1.0.1-windows-x64.zip -Algorithm SHA256
   ```

3. Extraia para uma pasta **gravável** (logs, relatórios e estado são
   criados ao lado do executável — evite `Program Files`).
4. Execute `Fakturama-RPA.exe` (menu) ou use os argumentos de linha de
   comando. O executável **não requer Python instalado**.

Conteúdo do pacote:

```text
Fakturama-RPA/
├── Fakturama-RPA.exe
├── config.toml
├── Produtos.xlsx
├── Imagens Produtos/
└── LEIA-ME.txt
```

## Configuração portátil

O aplicativo resolve todos os caminhos a partir da pasta do executável
(quando empacotado) ou da raiz do projeto (quando rodado pelo código).
Opcionalmente, um `config.toml` nessa pasta sobrescreve os padrões;
caminhos relativos são resolvidos em relação a ela e caminhos absolutos
são aceitos:

```toml
[fakturama]
exe_path = 'C:\Program Files\Fakturama2\Fakturama.exe'
db_dir   = 'C:\Program Files\Fakturama2\Database'

[paths]
spreadsheet = "Produtos.xlsx"
images_dir  = "Imagens Produtos"
logs_dir    = "logs"
reports_dir = "reports"
state_dir   = "state"
```

- Sem `config.toml`, os padrões acima são aplicados.
- `config.toml` inválido gera mensagem de erro clara e código de saída 2.

## Pré-requisitos do Fakturama

- Fakturama2 instalado no Windows, com a interface em **inglês**
  (os seletores usam rótulos originais: `Item Number`, `Price (gross)`,
  `Save the current contents`…).
- Caminho padrão `C:\Program Files\Fakturama2` — outro local deve ser
  informado no `config.toml`.
- A pasta `Database` do Fakturama precisa ser legível (leitura por
  replay do HSQLDB; a automação **nunca escreve** diretamente no banco).
- O Fakturama pode estar aberto ou fechado (é iniciado automaticamente
  quando necessário).

## Configuração da planilha e das imagens

- Planilha: `Produtos.xlsx`, aba `Planilha1` (se ausente, usa a primeira
  aba com aviso).
- Colunas obrigatórias:

  | Coluna | Conteúdo |
  |---|---|
  | `ID` | Item Number (único; não reutilize IDs existentes) |
  | `Nome` | Nome do produto |
  | `Categoria` | Categoria (digitada no combo; criada ao salvar se nova) |
  | `GTIN` | Código GTIN/EAN |
  | `Supplier` | Código do fornecedor |
  | `Descrição` | Texto completo da descrição |
  | `Imagem` | Nome do arquivo dentro de `Imagens Produtos/` |
  | `Preço` | Preço de venda (pt-BR ou numérico) |
  | `Custo` | Custo (pt-BR ou numérico) |
  | `Estoque` | Quantidade em estoque |

- Extensões de imagem aceitas: `.jpg`, `.jpeg`, `.png`, `.bmp`, `.gif`.
- A associação é feito pelo nome do arquivo (sem diferenciar maiúsculas).
- Imagens não referenciadas são reportadas como órfãs (aviso no log).

> A planilha e as imagens incluídas neste repositório são **dados de
> exemplo fictícios** para demonstração.

## Instalação e execução pelo código-fonte

```bash
uv sync                # cria .venv com dependências + dev (pytest, PyInstaller)
uv run mentoria-automacao-erp --dry-run
```

Alternativa via módulo: `uv run python -m mentoria_automacao_erp --dry-run`.

## Comandos CLI

| Comando | Descrição |
|---|---|
| `mentoria-automacao-erp` (sem argumentos) | Abre o menu interativo |
| `--dry-run` | Valida planilha e imagens sem abrir o Fakturama |
| `--single ID` | Cadastra somente o produto com o ID informado |
| `--full` | Cadastra todos os produtos pendentes |
| `--resume` | Retoma pendentes + `NEEDS_REVIEW` sem duplicar |
| `--reprocess` | Reprocessa apenas registros `FAILED` |
| `--check` | Diagnostica ambiente, dependências e janela do Fakturama |
| `--allow-discard-drafts` | Autoriza fechar rascunhos abertos no Fakturama que não foram criados por esta execução (sem isso, o robô para e pede revisão; no menu, a confirmação é interativa `[s/N]`) |
| `--log-level DEBUG\|INFO\|WARNING\|ERROR` | Nível de log (padrão `INFO`) |
| `--help` | Ajuda |

```bash
uv run mentoria-automacao-erp --single 4
uv run mentoria-automacao-erp --full --log-level DEBUG
Fakturama-RPA.exe --dry-run
```

Códigos de saída (precedência `2 > 1 > 3 > 0`):

| Código | Quando |
|---|---|
| `0` | Tudo correto no escopo do modo |
| `1` | `FAILED`, `VALIDATION_ERROR` ou `IMAGE_NOT_FOUND` no escopo |
| `2` | Erro de execução/configuração (continua igual para `--check`: janela fechada não reprova) |
| `3` | `NEEDS_REVIEW` (inclui parada de segurança de rascunho/diálogo) no escopo |

- `--dry-run` avalia validação e imagens de toda a planilha e **ignora
  estado histórico** (só `VALIDATION_ERROR`/`IMAGE_NOT_FOUND` geram exit 1).
- `--single ID` considera somente o produto selecionado.
- `--full`, `--resume` e `--reprocess` consideram todos os registros.

## Modo dry-run

`--dry-run` (ou opção 1 do menu) lê a planilha, valida campos, confere
imagens, mostra o relatório de ambiente e grava o CSV **sem abrir o
Fakturama**. Execute antes de qualquer lote.

```text
Ambiente:
  Planilha:    C:\Fakturama-RPA\Produtos.xlsx (ok)
  Imagens:     C:\Fakturama-RPA\Imagens Produtos (ok)
  Fakturama:   C:\Program Files\Fakturama2\Fakturama.exe (ok)
  Banco:       C:\Program Files\Fakturama2\Database (ok)
...
Resumo da execução
  Modo:                     dry-run
  Produtos encontrados:     9
  Cadastrados (SUCCESS):    0
  Já existentes:            0
  Erros de validação:       0
  Imagem não encontrada:    0
  Falhas:                   0
  Revisão humana:           0
  Pendentes:                9
  Duração:                  0.3s
  Relatório:                ...\reports\produtos_20261230_153403.csv
```

## Prevenção de duplicidades

1. **Pré-checagem reconciliada no banco**: antes de cadastrar, o Item
   Number é consultado no HSQLDB e **todos os campos são comparados**
   (nome, categoria sem caixa, GTIN, fornecedor, descrição exata, preço,
   custo, estoque com tolerância de 0,005 e SHA-256 da imagem). Existente
   conferente vira `ALREADY_EXISTS` e é pulado; existente divergente,
   **duplicado no banco** ou leitura indeterminada vira `NEEDS_REVIEW`
   (não altera o ERP).
2. **Estado persistente**: `state/state.json` guarda o status por produto;
   `--full` processa apenas `PENDING`.
3. **Validação da planilha**: IDs duplicados são rejeitados antes de
   qualquer interação.
4. **Pós-verificação reconciliada**: após salvar, o Item Number é
   conferido e reconciliado no banco; sem confirmação, com divergência,
   duplicidade ou leitura indeterminada, o resultado é `NEEDS_REVIEW`,
   nunca sucesso silencioso.

> Homologado com 9 produtos (IDs 2–10): contagem exata de 9 registros no
> banco, zero duplicatas, persistência confirmada após reiniciar o
> Fakturama. Extração real de 9 CLOBs de descrição e 9 BLOBs de imagem
> (SHA-256 idêntico aos arquivos) validada no banco de homologação.

## Tratamento de erros e recuperação

- Cada falha de interface levanta `FakturamaError` com a etapa (`window`,
  `open_editor`, `fill`, `image`, `save`, `cleanup`, `verify`…), registrada
  no CSV e no `state.json`.
- **Proteção de rascunhos e diálogos (parada de segurança)**:
  - O robô só descarta rascunhos criados por ele mesmo. Rascunho aberto
    por uma pessoa exige `--allow-discard-drafts` ou confirmação
    interativa no menu; sem autorização, nada é fechado, o produto vira
    `NEEDS_REVIEW` (etapa `drafts`) e o lote é interrompido (exit 3).
  - Diálogos conhecidos são tratados por whitelist (`Save Parts` no
    contexto de salvar/descartar). Qualquer outro diálogo só é respondido
    após confirmação; sem confirmação, nada é clicado, o produto vira
    `NEEDS_REVIEW` (etapa `dialog`) e o lote para (exit 3).
- Janela do Fakturama minimizada é restaurada antes de interagir.
- Timeouts configuráveis em `config.py` (`TIMEOUT_WINDOW_S`,
  `TIMEOUT_ELEMENT_S`, `TIMEOUT_DIALOG_S`, `TIMEOUT_SAVE_S`).
- Execuções interrompidas: produtos em `PROCESSING` viram `NEEDS_REVIEW`
  na retomada (reconciliação humana) e podem ser retomados com `--resume`.
- Falhas isoladas: `--reprocess` reprocessa apenas `FAILED`.
- **Valores numéricos**: o Fakturama rejeita texto programático nesses
  campos (o widget reverte no focus-out). A automação digita os valores de
  verdade e confirma com `Tab`, validando a leitura após o commit.
- **Recuperação de números errados** (pelo código-fonte):

  ```bash
  uv run python tools/fix_product_numbers.py 2 3
  ```

  Reabre o produto pela lista, regrava preço/custo/estoque com digitação
  real + Tab e salva pela toolbar. Confirma o alvo pelo campo *Item
  Number* antes de alterar.

## Auditoria dos produtos cadastrados

```bash
uv run python tools/audit_products.py            # todos os produtos
uv run python tools/audit_products.py --only 4   # um produto
```

Relê o banco do Fakturama (replay somente-leitura) e compara com a
planilha usando a mesma reconciliação do cadastro: **nome, descrição
(texto completo decodificado do CLOB), imagem (conteúdo do BLOB comparado
por SHA-256 com o arquivo), GTIN, fornecedor, categoria, preço, custo e
estoque**. Duplicidade de Item Number, LOB com metadados ausentes ou
tamanho inconsistente e conteúdo ilegível reprovam a auditoria. Sai com
`0` quando tudo confere e `1` em caso de divergência.

Resultado da homologação: **9/9 produtos conferem** (com descrição e
imagem conferidas por conteúdo).

## Testes automatizados

```bash
uv run pytest tests/ -q
```

**192 testes passando**, cobrindo leitura da planilha, validações,
associação de imagens, replay do HSQLDB (escapes, LOBs CLOB/BLOB,
tamanhos e metadados inconsistentes, duplicidade de item, unidade de
medida), reconciliação campo a campo (texto, números, imagem por
SHA-256), máquina de estados (pré e pós-reconciliação, parada de
segurança), proteção de rascunhos e diálogos, relatórios,
formatação/parsing de números, comportamento da interface (commit
numérico com Tab, restauração de janela minimizada), além de configuração
(`config.toml`, modo frozen), menu interativo (confirmação), CLI, códigos
de saída e diagnóstico `--check`.

## Instruções para gerar o executável

Pré-requisitos: Windows 64 bits, `uv` e dependências de desenvolvimento
(`uv sync` instala o PyInstaller do grupo `dev`).

```bash
# Somente o executável → dist/Fakturama-RPA.exe
uv run pyinstaller packaging/Fakturama-RPA.spec --clean --noconfirm --distpath dist --workpath build/pyinstaller

# Executável + pacote ZIP + SHA-256
uv run python tools/build_release.py --version 1.0.1
```

Notas de build:

- Padrão `--onefile` (executável único, sem pasta de DLLs); startup
  levemente maior pela extração em diretório temporário.
- `pyinstaller` é dependência de **desenvolvimento/build**, não operacional.
- `build/` e `dist/` não são versionados; o executável é distribuído via
  GitHub Releases.

## Limitações conhecidas

- **Windows only** (UI Automation + pywin32).
- **Interface do Fakturama em inglês** — seletores baseados nos rótulos
  originais.
- **Executável não assinado digitalmente** — o SmartScreen pode alertar.
- **Pasta gravável** — logs/reports/state são criados ao lado do exe.
- **Campos numéricos** exigem digitação real (limitação do Fakturama).
- **`fix_product_numbers.py`** não está no executável e usa coordenadas
  do grid da lista (a lista não expõe linhas na UIA), com confirmação do
  Item Number antes de alterar.
- **Validação em máquina sem Python**: não foi possível testar em um
  Windows fisicamente sem Python; foi simulado executando o exe com
  `PATH` mínimo e `PYTHONHOME`/`PYTHONPATH` removidos.
- **`mouse.jpg`** é imagem órfã na pasta de exemplo (não referenciada na
  planilha).
- **Leitura do banco do Fakturama** por replay dos arquivos HSQLDB
  (somente leitura): os dados aparecem conforme o checkpoint do app.
- **Leitura de LOBs (descrição/imagem)** depende do layout HSQLDB
  observado na versão homologada (`Database.lobs` em blocos de 32.768
  bytes, CLOB em UTF-16LE). Qualquer inconsistência de metadados, tamanho
  ou conteúdo torna o campo **indeterminado** e o resultado é
  `NEEDS_REVIEW` (cadastro) ou reprovação (auditoria) — nunca um falso
  positivo.
- **Sem correção automática de divergências**: produto existente com
  campos diferentes da planilha não é alterado pelo robô; fica em
  `NEEDS_REVIEW` para decisão humana.
- **Parada de segurança por design**: rascunho aberto por uma pessoa ou
  diálogo fora da whitelist interrompe o lote com exit 3; é necessário
  resolver na interface (ou autorizar descarte com
  `--allow-discard-drafts`) e retomar com `--resume`.
- **`SUCCESS` histórico não é revalidado automaticamente**: a
  reconciliação completa ocorre na pré-checagem e no pós-save de cada
  execução; para conferir cadastros antigos use `tools/audit_products.py`.
- **Sem cadastro real durante a validação do executável**: os 9 produtos
  homologados não foram alterados; o teste manual de rascunho apenas abre
  um rascunho e o cancela sem salvar.

## Licença

MIT — veja [LICENSE](LICENSE).

## Autor

**Luiz Felipe Martins (LFMartins94)**

- GitHub: [@LFMartins94](https://github.com/LFMartins94)
- E-mail: luiz.felip94@gmail.com
- Projeto: [fakturama-rpa](https://github.com/LFMartins94/fakturama-rpa)

---

## English summary

**Fakturama RPA** is a Python desktop RPA project that automates product
registration, validation and auditing in the **Fakturama2** ERP from an
Excel spreadsheet and an image folder, using Windows UI Automation
(`pywinauto` + `pywin32`) and `openpyxl`.

Highlights:

- End-to-end product registration through the Fakturama UI (text fields,
  numeric fields with real typing + Tab commit, picture attachment via
  *Select a Picture* and toolbar Save), reading the app's HSQLDB database
  in read-only mode (replay) for pre-checks and post-save verification.
- Four-layer duplicate prevention: content-reconciled database
  pre-check, persistent state (`state/state.json`), spreadsheet duplicate
  validation and content-reconciled post-save verification.
- Safety guardrails: only self-created drafts are discarded; human-opened
  drafts and unknown dialogs stop the batch with `NEEDS_REVIEW` and exit
  code 3 unless explicitly authorized (`--allow-discard-drafts` or
  interactive confirmation in the menu).
- Full field reconciliation against the real database (description CLOB
  text, image BLOB SHA-256, numbers with tolerance) both before and after
  saving; existing products that diverge or are duplicated in the
  database are never modified and are flagged for review.
- Scoped exit codes (0 ok, 1 failures, 2 execution/config error,
  3 needs review) for CLI automation.
- Dry-run validation, per-run CSV reports, structured logs, resume and
  reprocess modes, interactive menu for the standalone executable, and a
  preserved CLI for automation.
- Standalone Windows executable built with PyInstaller (`--onefile`,
  reproducible `.spec`), portable configuration via `config.toml` next to
  the executable, and a distribution ZIP with example data.
- Independent audit tool comparing spreadsheet data against the
  Fakturama database by content (name, description CLOB text, image BLOB
  SHA-256, GTIN, supplier, category, price, cost, stock).
- **192 automated tests** passing with `pytest`; production-validated
  with 9 products (2–10) showing zero duplicates and persistence after
  restarting Fakturama.

Usage (source):

```bash
uv sync
uv run mentoria-automacao-erp --dry-run
uv run mentoria-automacao-erp --full
```

License: MIT.
