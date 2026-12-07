# Documento Técnico — ERP Horizonte Bikes (1ª VA)

| Campo | Informação |
| :--- | :--- |
| **Projeto** | **Horizonte Bikes — Sistema Integrado de Gestão (ERP & BI)** |
| **Disciplina** | Sistemas de Informação e Tecnologias (BCC — UFAPE) |
| **Professor** | Dr. Assuero Fonseca Ximenes |
| **Período Letivo** | 2026.2 |
| **Etapa Avaliativa** | **1ª VA — Desenvolvimento do Sistema Transacional (ERP) e Documentação Técnica** |
| **Stack Tecnológica** | Python 3.11+, Streamlit, SQLAlchemy 2.0, Pydantic v2, PostgreSQL (Supabase), Google OAuth 2.0 (OIDC), FPDF2, Plotly, Pytest |

---

## 1. Descrição do Sistema

### 1.1 Contextualização Organizacional
A **Horizonte Bikes** representa uma empresa real de pequeno a médio porte no segmento de **Bike Shop (varejo especializado) e Oficina Mecânica de Bicicletas**, operando simultaneamente em duas frentes integradas:

1. **Varejo de Balcão (Loja / PDV):** comercialização de bicicletas novas, componentes, peças de reposição (pneus, câmaras, correntes, cassetes, pastilhas de freio) e acessórios (capacetes, iluminação).
2. **Oficina Especializada (Operacional / Serviços):** recepção de bicicletas de clientes para diagnóstico técnico, revisões preventivas, reparos corretivos e montagens, combinando **serviços de mão de obra**, **aplicação de peças unitárias do estoque** e **consumo controlado de insumos de bancada** (graxas, óleos minerais, fluidos selantes e desengraxantes).

No modelo tradicional sem integração (planilhas isoladas ou cadernos de balcão), lojas de bicicletas enfrentam problemas recorrentes: divergência entre estoque físico e sistema quando peças saem na oficina sem registro, perda de histórico de manutenção por bicicleta, descontos concedidos sem alçada, ausência de visibilidade sobre o custo real das mercadorias vendidas e descontrole sobre contas vencidas e fluxo de caixa.

### 1.2 Objetivo do Sistema
Desenvolver e publicar um **ERP modular e transacionalmente integrado** capaz de:
- Padronizar e registrar as operações cotidianas de Cadastros, Compras, Estoque, Vendas, Oficina (Ordens de Serviço) e Financeiro com integridade referencial em PostgreSQL.
- Assegurar rastreabilidade completa de autoria (via autenticação Google e perfis de acesso) e temporalidade (`TIMESTAMPTZ` / `DATE`) em todas as transações.
- Garantir impacto automático e atômico (ACID) entre os setores, eliminando retrabalho manual e inconsistência de saldos.
- Produzir uma base histórica imutável e analiticamente rica, pronta para alimentar diretamente os dashboards de **Business Intelligence (2ª VA)** sem uso de dados externos.

### 1.3 Escopo das Funcionalidades Implementadas (1ª VA)
- **Autenticação Google OAuth 2.0 / OIDC e Governança RBAC:** bloqueio de contas não autorizadas, controle de acesso por 4 perfis (`ADMIN`, `GERENTE`, `ATENDENTE`, `MECANICO`), modo de simulação de perfil exclusivo do `ADMIN` e painel de pré-cadastro/inativação de colaboradores.
- **Cadastros Mestres:** CRUD completo com validação matemática de CPF/CNPJ (Módulo 11) e inativação lógica (`ativo = FALSE`) para Clientes, Bicicletas vinculadas, Fornecedores, Categorias de Produto, Produtos de Revenda, Insumos de Oficina e Serviços de Mão de Obra.
- **Compras e Recebimento:** abertura, edição e cancelamento de pedidos a fornecedores, confirmação atômica de recebimento (com atualização de estoque, cálculo de custo médio ponderado e geração parcelada de Contas a Pagar) e estorno sincronizado pós-recebimento.
- **Estoque e Livro-Razão Imutável:** consulta paginada de saldos com alertas de *Ponto de Reposição* e *Sem Saldo*, extrato individual por item, livro-razão auditável completo, ajustes manuais auditados (`GERENTE`/`ADMIN`) e requisição interna de insumos fechados para bancada (`CONSUMO_OFICINA`).
- **Vendas de Balcão (PDV) e Orçamentos:** carrinho comercial com busca rápida, proteção contra venda de insumos internos, validação de alçadas de desconto (`10%` Balcão / `30%` Gestão), faturamento à vista (inclusive *Consumidor Final*) ou parcelado (exigindo cliente cadastrado), estorno integrado e emissão de **Comprovante de Venda em PDF** (`VD-AAAA-NNNN.pdf`).
- **Oficina Especializada (Ordens de Serviço):** ciclo completo em máquina de estados (`ABERTA → AGUARDANDO_APROVACAO → EM_MANUTENCAO → PRONTA → ENTREGUE | CANCELADA`), baixa automática de peças ao iniciar manutenção, exigência de ao menos 1 serviço, segregação entre bancada e caixa na entrega, trilha cronológica de SLA (`os_historico_status`), estorno integrado e **Comprovante de OS em PDF** (`OS-AAAA-NNNN.pdf`).
- **Módulo Financeiro Completo:** consolidação unificada das 4 origens (`COMPRA`, `VENDA`, `OS`, `MANUAL`), Contas a Receber e Contas a Pagar com detecção dinâmica de títulos vencidos, liquidação com preservação de valor original (juros/multas/descontos), lançamentos operacionais avulsos, gerenciamento do Plano de Contas, blindagem de títulos gerados por operações (`RN-FIN-05`) e **Fluxo de Caixa (Realizado vs. Projetado)** com conciliação por módulo e gráfico temporal interativo.

---

## 2. Descrição dos Módulos

| Módulo | Papel no Sistema | Principais Entidades | Relação com os Demais Módulos |
| :--- | :--- | :--- | :--- |
| **Autenticação & Usuários** | Autenticar via Google OAuth 2.0, controlar permissões (RBAC) e registrar autoria em todas as transações. | `usuarios` | Transversal: injeta `usuario_id` e valida alçadas em 100% dos serviços e telas. |
| **Cadastros Mestres** | Manter a base unificada de parceiros, frota atendida e catálogo comercial/técnico com exclusão lógica. | `clientes`, `bicicletas_clientes`, `fornecedores`, `categorias_produto`, `produtos`, `servicos` | Fornece os dados mestres consumidos por Compras, Estoque, Vendas e Oficina. |
| **Compras** | Gerenciar pedidos de reposição a fornecedores e entrada física de mercadorias/insumos. | `compras`, `itens_compra` | Consome `fornecedores` e `produtos`; ao receber, alimenta **Estoque** (saldo + custo médio) e **Financeiro** (Contas a Pagar). |
| **Estoque** | Garantir saldo físico não-negativo, localização, alertas de reposição e histórico imutável de movimentações. | `movimentacoes_estoque` *(e saldo/custo em `produtos`)* | Recebe entradas/saídas/estornos de **Compras**, **Vendas** e **Oficina**, além de registrar ajustes e consumo de bancada. |
| **Vendas (Balcão/PDV)** | Operar cotações (orçamentos) e vendas de varejo com faturamento e emissão de comprovante PDF. | `vendas`, `itens_venda` | Consome `clientes` e `produtos` (`REVENDA`); ao concluir, baixa **Estoque**, congela custo unitário e alimenta **Financeiro** (Contas a Receber). |
| **Operacional (Oficina / OS)** | Controlar o processo-fim da oficina: recepção, diagnóstico, manutenção técnica, peças, SLA e entrega. | `ordens_servico`, `os_servicos`, `os_pecas`, `os_historico_status` | Consome `clientes`, `bicicletas_clientes`, `servicos` e `produtos`; baixa **Estoque** em `EM_MANUTENCAO` e alimenta **Financeiro** em `ENTREGUE`. |
| **Financeiro** | Consolidar Contas a Pagar, Contas a Receber, despesas avulsas e Fluxo de Caixa (realizado vs. projetado). | `categorias_financeiras`, `lancamentos_financeiros` | Recebe automaticamente títulos de **Compras**, **Vendas** e **Oficina**, consolida despesas `MANUAL` e sustenta a análise de tesouraria. |
| **BI / Dashboard *(2ª VA)*** | Transformar os dados operacionais do PostgreSQL em KPIs executivos, análises temporais e suporte à decisão. | Views analíticas (`vw_*`) | Consome exclusivamente os dados históricos gravados pelos módulos da 1ª VA. |

---

## 3. Modelo de Dados (MER)

O banco de dados relacional no **PostgreSQL (Supabase)** foi modelado na **3ª Forma Normal (3FN)** com **18 tabelas**, versionado em [001_schema.sql](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/sql/001_schema.sql) e espelhado integralmente nos modelos SQLAlchemy 2.0 em `src/models/` (paridade validada automaticamente por `tests/test_models_schema.py`).

### 3.1 Diagrama Entidade-Relacionamento (MER)

```mermaid
erDiagram
    usuarios ||--o{ clientes : "cadastra"
    usuarios ||--o{ compras : "registra / recebe"
    usuarios ||--o{ vendas : "vende"
    usuarios ||--o{ ordens_servico : "abre / executa / entrega"
    usuarios ||--o{ movimentacoes_estoque : "audita"
    usuarios ||--o{ os_historico_status : "transiciona"
    usuarios ||--o{ lancamentos_financeiros : "gera / liquida"

    clientes ||--o{ bicicletas_clientes : "possui"
    clientes |o--o{ vendas : "compra"
    clientes ||--o{ ordens_servico : "solicita"
    bicicletas_clientes ||--o{ ordens_servico : "atendida em"

    categorias_produto ||--o{ produtos : "classifica"
    fornecedores ||--o{ compras : "fornece"

    compras ||--|{ itens_compra : "contem"
    produtos ||--o{ itens_compra : "adquirido em"

    vendas ||--|{ itens_venda : "contem"
    produtos ||--o{ itens_venda : "vendido em"

    ordens_servico ||--o{ os_servicos : "executa"
    servicos ||--o{ os_servicos : "aplicado em"
    ordens_servico ||--o{ os_pecas : "aplica"
    produtos ||--o{ os_pecas : "utilizado em"
    ordens_servico ||--|{ os_historico_status : "registra SLA"

    produtos ||--o{ movimentacoes_estoque : "movimenta"
    compras |o--o{ movimentacoes_estoque : "origina"
    vendas |o--o{ movimentacoes_estoque : "origina"
    ordens_servico |o--o{ movimentacoes_estoque : "origina"

    categorias_financeiras ||--o{ lancamentos_financeiros : "classifica"
    compras |o--o{ lancamentos_financeiros : "contas a pagar"
    vendas |o--o{ lancamentos_financeiros : "contas a receber"
    ordens_servico |o--o{ lancamentos_financeiros : "contas a receber"
```

### 3.2 Principais Entidades e Decisões de Modelagem
1. **Chaves Primárias e Estrangeiras `UUID` + Códigos Amigáveis (`RN-GER-04`):** todas as 18 tabelas utilizam `UUID` (`gen_random_uuid()`) com `ON DELETE RESTRICT` nas chaves estrangeiras para blindar a integridade histórica. Na interface e nos PDFs, o usuário interage apenas com códigos legíveis únicos (`produtos.sku`, `servicos.codigo`, `compras.codigo` [`CP-AAAA-NNNN`], `vendas.codigo` [`VD-AAAA-NNNN`] e `ordens_servico.codigo` [`OS-AAAA-NNNN`]).
2. **Precisão Monetária Exata (`RN-GER-03`):** todas as colunas financeiras utilizam `NUMERIC(12, 2)` no PostgreSQL e `decimal.Decimal` no Python, eliminando imprecisões de ponto flutuante e garantindo que a soma das parcelas seja sempre exatamente igual ao valor total (centavo residual alocado na 1ª parcela).
3. **Congelamento de Custo (`custo_unitario_momento`):** gravado em `itens_venda` e `os_pecas` no instante exato da baixa de estoque, assegurando cálculo fiel de margem bruta histórica na 2ª VA mesmo após novas compras alterarem o `custo_medio` futuro do produto.
4. **Imutabilidade e Rastreabilidade (`RN-GER-01`):**
   - Entidades cadastrais usam exclusão lógica (`ativo BOOLEAN`).
   - `movimentacoes_estoque` funciona como livro-razão *append-only* registrando `saldo_anterior`, `saldo_posterior`, `custo_unitario`, `usuario_id`, `criado_em` e `CHECK` de origem exclusiva (`compra_id`, `venda_id`, `ordem_servico_id` ou `motivo`).
   - `os_historico_status` registra cada mudança de estado da oficina com `TIMESTAMPTZ` para cálculo de tempo médio de aprovação, bancada (vs. `tempo_estimado_min`) e retirada.
5. **Restrições no Próprio Banco (`CHECK` Constraints):** impedem diretamente no SGBD `estoque_atual < 0`, `INSUMO_OFICINA` com `preco_venda` preenchido, quantidades não-positivas, status inválidos ou título `PAGO` sem `data_pagamento` e `valor_pago`.

---

## 4. Integração entre Módulos

O ERP garante que nenhum módulo opere de forma isolada. Todas as operações multi-módulo executam dentro de um gerenciador de transação atômica única (`transacao_atomica` em [database.py](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/src/config/database.py)): caso qualquer etapa falhe (ex.: estoque insuficiente ou erro de validação), todo o conjunto sofre `ROLLBACK` automático.

### 4.1 Fluxo Integrado de Dados no Sistema

```mermaid
flowchart TB
    AUTH["Autenticação Google & RBAC\n(usuario_id + perfil)"]
    CAD["Cadastros Mestres\n(Clientes, Bikes, Fornecedores, Produtos, Serviços)"]

    CMP["Compras\n(Pedidos e Recebimento)"]
    EST["Estoque\n(Saldo, Custo Médio e Livro-Razão)"]
    VEN["Vendas (PDV)\n(Orçamentos, Vendas e PDF)"]
    OFI["Oficina (OS)\n(Bancada, SLA, Entrega e PDF)"]
    FIN["Financeiro\n(Pagar, Receber, Manual e Fluxo de Caixa)"]

    AUTH -.->|"Auditoria e Alçada"| CMP & EST & VEN & OFI & FIN
    CAD --> CMP & VEN & OFI

    CMP -->|"RECEBIDA: +Saldo e Custo Médio Ponderado"| EST
    CMP -->|"RECEBIDA: +Despesa 1..N parcelas"| FIN

    VEN -->|"CONCLUIDA: -Saldo e Custo Congelado"| EST
    VEN -->|"CONCLUIDA: +Receita (PAGO à vista / PENDENTE a prazo)"| FIN

    OFI -->|"EM_MANUTENCAO: -Saldo peças (SAIDA_OS)"| EST
    OFI -->|"ENTREGUE: +Receita Serviços + Peças"| FIN
```

### 4.2 Detalhamento das Operações Multi-Módulo

1. **Recebimento de Compra (`CompraService.receber_compra` / `criar_e_receber_compra`):**
   - Bloqueia os registros de produtos afetados, grava `ENTRADA_COMPRA` em `movimentacoes_estoque`, incrementa `produtos.estoque_atual`, recalcula o **custo médio ponderado** em `Decimal` e gera automaticamente `1..N` parcelas `PENDENTE` em `lancamentos_financeiros` (`tipo = 'DESPESA'`, `origem = 'COMPRA'`, `compra_id`).
2. **Conclusão de Venda no Balcão (`VendaService.concluir_orcamento` / `criar_e_concluir_venda`):**
   - Valida disponibilidade física (`estoque_atual >= quantidade`) e natureza `REVENDA` de todos os itens; grava `SAIDA_VENDA` no livro-razão, deduz `estoque_atual`, congela `custo_unitario_momento` em `itens_venda`, gera títulos em `lancamentos_financeiros` (`tipo = 'RECEITA'`, `origem = 'VENDA'`, já `PAGO` se à vista ou `PENDENTE` se parcelado) e libera o **Comprovante PDF** (`VD-AAAA-NNNN.pdf`).
3. **Ciclo da Ordem de Serviço (`OrdemServicoService`):**
   - `ABERTA → AGUARDANDO_APROVACAO`: orçamento técnico sem movimentação de estoque ou financeiro.
   - `AGUARDANDO_APROVACAO → EM_MANUTENCAO`: valida e baixa imediatamente todas as peças da OS (`SAIDA_OS`, `estoque_baixado = TRUE`, `custo_unitario_momento` congelado). Adições ou remoções de peças durante a manutenção baixam (`SAIDA_OS`) ou devolvem (`ESTORNO_OS`) o estoque em tempo real.
   - `EM_MANUTENCAO → PRONTA`: exige ao menos 1 serviço de mão de obra vinculado.
   - `PRONTA → ENTREGUE`: executado exclusivamente por `ATENDENTE`/`GERENTE`/`ADMIN`; aplica validação de alçada de desconto, consolida `valor_servicos + valor_pecas - desconto`, gera `1..N` títulos em Contas a Receber (`origem = 'OS'`) e libera o **Comprovante de OS em PDF** (`OS-AAAA-NNNN.pdf`).
   - Todas as transições registram timestamp e autor em `os_historico_status`.
4. **Estornos Sincronizados sem Exclusão Física (`CompraService`, `VendaService`, `OrdemServicoService`, `FinanceiroService`):**
   - Cancelar uma operação já efetivada exige permissão `ESTORNAR_OPERACAO` (`GERENTE`/`ADMIN`) e justificativa obrigatória.
   - No **Estoque**, grava lançamentos inversos (`ESTORNO_COMPRA`, `ESTORNO_VENDA` ou `ESTORNO_OS`) recompondo o saldo.
   - No **Financeiro**, marca parcelas `PENDENTE` como `CANCELADO` e, para parcelas já liquidadas (`PAGO`), preserva o lançamento original intacto gerando automaticamente um **lançamento compensatório inverso (`PAGO`)** vinculado ao mesmo documento gerador.
5. **Consumo de Insumos de Bancada (`EstoqueService.requisitar_insumo_oficina`):**
   - Baixa embalagens fechadas de itens `INSUMO_OFICINA` (`CONSUMO_OFICINA`) sem cobrança avulsa ao cliente, gravando `quantidade * custo_medio` para compor a margem operacional da oficina na 2ª VA.

---

## 5. Regras de Negócio e Controle de Acesso (RBAC)

O catálogo completo e detalhado encontra-se em [regras_de_negocio.md](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/docs/regras_de_negocio.md). A tabela abaixo sintetiza os principais grupos de regras implementadas e suas justificativas no domínio da Horizonte Bikes:

| Grupo | Regras-Chave Implementadas | Justificativa no Domínio |
| :--- | :--- | :--- |
| **`RN-AUTH`** | Login Google obrigatório com vínculo prévio ativo (`RN-AUTH-01`); 4 perfis com segregação de funções (`RN-AUTH-02`); auditoria obrigatória de `usuario_id` e `timestamp` (`RN-AUTH-03`); proteção contra remoção do último `ADMIN`. | Evita acesso de terceiros na URL pública, protege informações sensíveis (custos, fornecedores e caixa) e garante responsabilização por cada ação. |
| **`RN-CAD`** | Exclusão lógica `ativo = FALSE` (`RN-CAD-01`); validação matemática real de CPF/CNPJ Módulo 11 e unicidade de `SKU`/código (`RN-CAD-02`); vínculo obrigatório bike → cliente (`RN-CAD-03`); separação `REVENDA` vs. `INSUMO_OFICINA` e bloqueio de edição direta de saldo/custo no CRUD (`RN-CAD-04`). | Preserva integridade histórica para o BI, impede documentos fictícios/duplicados e assegura que o saldo de estoque nunca seja adulterado fora do livro-razão. |
| **`RN-CMP`** | Estados `ABERTA`, `RECEBIDA`, `CANCELADA` (`RN-CMP-01`); fornecedor e itens ativos com valor positivo (`RN-CMP-02`); recebimento atômico com custo médio ponderado e Contas a Pagar (`RN-CMP-03`); imutabilidade pós-recebimento com estorno sujeito a saldo disponível (`RN-CMP-04`). | Garante acurácia do custo de reposição e sincronismo rigoroso entre mercadoria recebida e compromissos com fornecedores. |
| **`RN-EST`** | Proibição absoluta de saldo negativo (`RN-EST-01`); livro-razão obrigatório em toda variação (`RN-EST-02`); ajustes auditados restritos à gestão (`RN-EST-03`); alerta automático de estoque crítico `<= estoque_minimo` (`RN-EST-04`); consumo de bancada exclusivo para `INSUMO_OFICINA` (`RN-EST-05`). | Elimina furos de estoque, evita que insumos de uso interno sejam vendidos no balcão e viabiliza alertas proativos de reposição. |
| **`RN-VEN`** | Orçamento sem baixa vs. Venda concluída (`RN-VEN-01`); cliente opcional à vista e obrigatório a prazo (`RN-VEN-02`); preço de tabela e alçada de desconto `10%` Balcão / `30%` Gestão (`RN-VEN-03`); faturamento atômico + PDF (`RN-VEN-04`); estorno sincronizado (`RN-VEN-05`); atribuição de vendedor para KPIs (`RN-VEN-06`). | Agiliza o atendimento no balcão mantendo controle rígido de margem, crédito a prazo e desempenho comercial individual. |
| **`RN-OFI`** | Máquina de estados em 6 etapas (`RN-OFI-01`); 1 mecânico principal responsável (`RN-OFI-02`); baixa de peças somente na manutenção (`RN-OFI-03`); mínimo de 1 serviço para concluir (`RN-OFI-04`); segregação de entrega financeira e PDF (`RN-OFI-05`); log de SLA (`RN-OFI-06`). | Reflete o fluxo real de uma oficina de bicicletas, separa execução técnica do recebimento em caixa e produz métricas fidedignas de SLA. |
| **`RN-FIN`** | Rastreabilidade por origem e FK (`RN-FIN-01`); lançamentos avulsos `MANUAL` (`RN-FIN-02`); baixa preservando `valor_original` e impedindo data futura (`RN-FIN-03`); inadimplência dinâmica por `data_vencimento < CURRENT_DATE` (`RN-FIN-04`); bloqueio de cancelamento manual de títulos operacionais (`RN-FIN-05`). | Assegura fechamento contábil confiável entre tesouraria e operação, preservando histórico de juros/descontos e evitando títulos órfãos. |

### 5.1 Matriz de Segregação de Funções (RBAC)

| Módulo / Capacidade | `ADMIN` | `GERENTE` | `ATENDENTE` | `MECANICO` |
| :--- | :---: | :---: | :---: | :---: |
| Gestão de Usuários e Perfis | Total | — | — | — |
| Clientes e Bicicletas | Total | Total | CRUD + Inativar | Consultar + Cadastrar/Editar Bike *(sem inativar)* |
| Fornecedores, Produtos (Custo) e Serviços | Total | Total | Consulta *(sem custo)* | Consulta técnica *(sem custo)* |
| Compras e Recebimento | Total | Total | — | — |
| Estoque (Saldos / Ajustes / Bancada) | Total | Total | Consulta | Consulta + `CONSUMO_OFICINA` |
| Vendas (Balcão / Orçamentos) | Total | Total *(desc. 30% + estorno)* | Operar *(desc. 10%)* | — |
| Oficina — Recepção e Entrega (`ENTREGUE`) | Total | Total | Sim | — *(vedado por segregação)* |
| Oficina — Bancada e Execução (`PRONTA`) | Total | Total | Acompanhamento | Sim |
| Financeiro (Pagar, Receber, Caixa) | Total | Total | — *(alimentado via Venda/OS)* | — |
| Business Intelligence *(2ª VA)* | Total | Total | — | — |

---

## 6. Arquitetura do Sistema e Qualidade

### 6.1 Monólito Modular em Camadas
Atendendo à Seção 5 do edital e à restrição de deploy unificado no **Streamlit Community Cloud**, o sistema foi estruturado como um **Monólito Modular em Camadas** com fronteiras rígidas de responsabilidade:

```text
ERP-horizonte-bikes/
├── .streamlit/              # Configuração visual e template de segredos (secrets.toml ignorado no Git)
├── docs/                    # Edital, regras de negócio, MER, plano incremental e documentação 1ª VA
├── scripts/                 # CLI idempotente de bootstrap e carga histórica de 6 meses
├── sql/                     # DDL versionado (001_schema.sql) e seeds base (002_seed_base.sql)
├── src/
│   ├── config/              # Engine SQLAlchemy cacheado (st.cache_resource), sessão e OAuth
│   ├── models/              # 18 entidades ORM SQLAlchemy 2.0 (UUID, FKs, CHECKs, índices)
│   ├── schemas/             # Contratos DTO e validações estritas com Pydantic v2 + Decimal
│   ├── repositories/        # Consultas SQL paginadas (LIMIT/OFFSET) e escrita pura na Session
│   ├── services/            # Regras de negócio (RN-*), RBAC e transações ACID multi-módulo
│   ├── ui/                  # Interface Streamlit (theme, components, session e pages)
│   └── utils/               # Geradores de PDF (fpdf2) e formatadores PT-BR (R$, datas, CPF/CNPJ)
├── tests/                   # Suíte automatizada Pytest (domínio, banco, PDF, RBAC e AppTest UI)
├── app.py                   # Entrypoint: gate OAuth Google, sidebar e roteamento por perfil
└── requirements.txt         # Dependências Python puras compatíveis com Streamlit Cloud
```

**Justificativa das Decisões Arquiteturais:**
- **Desacoplamento total entre UI e Domínio:** `src/ui/` jamais importa `sqlalchemy` nem executa regras de negócio; `src/services/` jamais importa `streamlit`. Isso permite testar toda a lógica transacional e o motor de carga histórica de forma determinística e rápida com `pytest`.
- **Controle Transacional Centralizado:** `repositories` operam apenas sobre a `Session` recebida (`flush`), enquanto `services` abrem e confirmam a transação atômica (`transacao_atomica`), garantindo consistência ACID em operações compostas.
- **UX Escalável e Design System Coerente:** todas as listagens utilizam paginação SQL real (`LIMIT 20 / OFFSET` via `ResultadoPaginado`), seleção direta de linha na tabela (`on_select="rerun"`), buscas rápidas de vínculo com `LIMIT 20` e formulários modais (`@st.dialog`), evitando degradação de memória com o crescimento do banco. A interface adota uma paleta sólida de alto contraste (60% Azul Marinho `#14213D`, 30% Creme `#F4EDE0` e 10% Coral `#FF5C4D`) com ícones vetoriais Material Symbols.
- **Infraestrutura Cloud-Ready:** engine PostgreSQL gerenciado com `st.cache_resource` e `prepare_threshold=None` para operar estavelmente sobre o *Transaction Pooler* do Supabase (porta `6543` com `sslmode=require`), comprovantes gerados em memória com `fpdf2` (100% Python, sem binários externos) e segredos isolados em `st.secrets`.

### 6.2 Verificação Automatizada e Carga Histórica
- **Suíte de Testes (`tests/`):** cobre integridade do schema das 18 tabelas e constraints SQL, autenticação/RBAC, validação Módulo 11 de CPF/CNPJ, custo médio ponderado, divisão exata de centavos em parcelas, ciclos completos de Compras/Estoque/Vendas/Oficina/Financeiro, geração de PDFs, paginação/AppTest de todas as telas e validação integral da carga histórica.
- **População Histórica Realista (`SeedHistoricoService`):** executa 6 meses de operação simulada (compras, vendas, orçamentos, OS com SLA variado por mecânico, consumo de insumos de bancada, ajustes, estornos e baixas financeiras com juros/descontos) **100% através dos próprios `services`**, assegurando aderência total à Seção 9.3 do edital e preparando uma base fidedigna para a **2ª VA (Business Intelligence)**.
