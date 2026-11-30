# Modelo Entidade-Relacionamento (MER) — ERP Horizonte Bikes

**Disciplina:** Sistemas de Informação e Tecnologias (UFAPE — 2026.2)  
**SGBD Alvo:** PostgreSQL 15+ (Supabase)

---

## 1. Diretrizes de Modelagem

O modelo relacional foi projetado na **3ª Forma Normal (3FN)** com foco em cinco pilares exigidos pela 1ª e 2ª VA:
1. **Padronização `UUID` + Códigos Amigáveis (`RN-GER-04`):** todas as chaves primárias (`PK`) e estrangeiras (`FK`) utilizam o tipo nativo `UUID` (`DEFAULT gen_random_uuid()`), prevenindo enumeração sequencial e conflitos de *sequence* em cargas iniciais (*seeds*), enquanto documentos e itens expõem códigos legíveis únicos (`CP-`, `VD-`, `OS-`, `SKU`).
2. **Integridade Referencial Forte:** chaves estrangeiras explícitas (`FOREIGN KEY`) em todas as relações, inclusive conectando `movimentacoes_estoque` e `lancamentos_financeiros` às suas operações geradoras (`compras`, `vendas`, `ordens_servico`).
3. **Imutabilidade Histórica (`RN-GER-01`):** ausência de exclusão física; entidades mestras possuem `ativo BOOLEAN`, documentos operacionais possuem máquina de status e tabelas de razão (`movimentacoes_estoque`, `os_historico_status`) são *append-only*.
4. **Precisão Financeira e Margem Real (`RN-GER-03`):** todos os campos monetários usam `NUMERIC(12,2)` e os itens vendidos/aplicados congelam `custo_unitario_momento` no ato da baixa para garantir cálculo fiel de lucro bruto no BI, mesmo quando o custo de reposição variar no futuro.
5. **Temporalidade para SLA e Séries Temporais (2ª VA):** uso padronizado de `TIMESTAMPTZ` nas transições de estado e `DATE` para competência, vencimento e liquidação financeira.

---

## 2. Diagrama Entidade-Relacionamento (MER)

```mermaid
erDiagram
    usuarios ||--o{ clientes : "cadastra"
    usuarios ||--o{ compras : "registra / recebe"
    usuarios ||--o{ vendas : "vende"
    usuarios ||--o{ ordens_servico : "abre / executa / entrega"
    usuarios ||--o{ movimentacoes_estoque : "executa"
    usuarios ||--o{ os_historico_status : "altera status"
    usuarios ||--o{ lancamentos_financeiros : "gera / liquida"

    clientes ||--o{ bicicletas_clientes : "possui"
    clientes |o--o{ vendas : "compra (opcional a vista)"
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
    ordens_servico ||--o{ os_pecas : "utiliza"
    produtos ||--o{ os_pecas : "aplicado em"
    ordens_servico ||--|{ os_historico_status : "registra SLA"

    produtos ||--o{ movimentacoes_estoque : "movimenta"
    compras |o--o{ movimentacoes_estoque : "origina entrada/estorno"
    vendas |o--o{ movimentacoes_estoque : "origina saida/estorno"
    ordens_servico |o--o{ movimentacoes_estoque : "origina saida/estorno"

    categorias_financeiras ||--o{ lancamentos_financeiros : "classifica"
    compras |o--o{ lancamentos_financeiros : "gera contas a pagar"
    vendas |o--o{ lancamentos_financeiros : "gera contas a receber"
    ordens_servico |o--o{ lancamentos_financeiros : "gera contas a receber"

    usuarios {
        uuid id PK
        varchar nome
        varchar email UK "Conta Google"
        varchar google_sub UK "ID OIDC Google"
        varchar perfil "ADMIN | GERENTE | ATENDENTE | MECANICO"
        boolean ativo
        timestamptz ultimo_login_em
        timestamptz criado_em
    }

    clientes {
        uuid id PK
        varchar nome
        varchar cpf_cnpj UK "Opcional, unico quando informado"
        varchar telefone
        varchar email
        text endereco
        boolean ativo
        uuid criado_por_id FK
        timestamptz criado_em
    }

    bicicletas_clientes {
        uuid id PK
        uuid cliente_id FK
        varchar marca
        varchar modelo
        varchar aro
        varchar cor
        varchar numero_serie
        boolean ativo
        timestamptz criado_em
    }

    fornecedores {
        uuid id PK
        varchar razao_social
        varchar nome_fantasia
        varchar cnpj_cpf UK
        varchar contato_nome
        varchar telefone
        varchar email
        boolean ativo
        timestamptz criado_em
    }

    categorias_produto {
        uuid id PK
        varchar nome UK
        text descricao
        boolean ativo
    }

    produtos {
        uuid id PK
        uuid categoria_id FK
        varchar sku UK "Ex: PNEU-29-001"
        varchar nome
        varchar tipo_item "REVENDA | INSUMO_OFICINA"
        varchar unidade "UN | PAR | KIT | FRASCO | POTE | GALAO"
        numeric custo_medio "NUMERIC(12,2) >= 0"
        numeric preco_venda "NUMERIC(12,2) > 0 p/ REVENDA"
        integer estoque_atual "CHECK >= 0"
        integer estoque_minimo "CHECK >= 0"
        varchar localizacao
        boolean ativo
        timestamptz atualizado_em
    }

    servicos {
        uuid id PK
        varchar codigo UK "Ex: SRV-REV-01"
        varchar nome
        text descricao
        numeric preco_base "NUMERIC(12,2) > 0"
        integer tempo_estimado_min
        boolean ativo
    }

    compras {
        uuid id PK
        varchar codigo UK "Ex: CP-2026-0001"
        uuid fornecedor_id FK
        uuid usuario_id FK
        uuid recebido_por_id FK
        varchar numero_nota
        varchar status "ABERTA | RECEBIDA | CANCELADA"
        numeric valor_total "NUMERIC(12,2) > 0"
        date data_emissao
        timestamptz recebida_em
        timestamptz cancelada_em
        text motivo_cancelamento
        timestamptz criado_em
    }

    itens_compra {
        uuid id PK
        uuid compra_id FK
        uuid produto_id FK
        integer quantidade "CHECK > 0"
        numeric custo_unitario "NUMERIC(12,2) > 0"
        numeric subtotal "NUMERIC(12,2) > 0"
    }

    movimentacoes_estoque {
        uuid id PK
        uuid produto_id FK
        uuid usuario_id FK
        varchar tipo "ENTRADA_COMPRA | SAIDA_VENDA | SAIDA_OS | CONSUMO_OFICINA | ESTORNO_* | AJUSTE_*"
        integer quantidade "CHECK > 0"
        integer saldo_anterior "CHECK >= 0"
        integer saldo_posterior "CHECK >= 0"
        numeric custo_unitario "Custo no momento"
        uuid compra_id FK
        uuid venda_id FK
        uuid ordem_servico_id FK
        text motivo
        timestamptz criado_em
    }

    vendas {
        uuid id PK
        varchar codigo UK "Ex: VD-2026-0001"
        uuid cliente_id FK "NULL permitido em venda a vista"
        uuid vendedor_id FK
        varchar status "ORCAMENTO | CONCLUIDA | CANCELADA"
        numeric subtotal
        numeric desconto
        numeric valor_total "NUMERIC(12,2) > 0"
        varchar forma_pagamento
        integer numero_parcelas
        timestamptz concluida_em
        timestamptz cancelada_em
        text motivo_cancelamento
        timestamptz criado_em
    }

    itens_venda {
        uuid id PK
        uuid venda_id FK
        uuid produto_id FK
        integer quantidade "CHECK > 0"
        numeric preco_unitario "NUMERIC(12,2) > 0"
        numeric custo_unitario_momento "Congelado p/ margem BI"
        numeric subtotal
    }

    ordens_servico {
        uuid id PK
        varchar codigo UK "Ex: OS-2026-0001"
        uuid cliente_id FK
        uuid bicicleta_id FK
        uuid mecanico_id FK
        uuid aberto_por_id FK
        uuid entregue_por_id FK
        varchar status "ABERTA | AGUARDANDO_APROVACAO | EM_MANUTENCAO | PRONTA | ENTREGUE | CANCELADA"
        text problema_relatado
        text diagnostico_tecnico
        numeric valor_servicos
        numeric valor_pecas
        numeric desconto
        numeric valor_total
        varchar forma_pagamento
        integer numero_parcelas
        timestamptz previsao_entrega
        timestamptz aprovada_em
        timestamptz pronta_em
        timestamptz entregue_em
        timestamptz cancelada_em
        timestamptz criado_em
    }

    os_servicos {
        uuid id PK
        uuid ordem_servico_id FK
        uuid servico_id FK
        integer quantidade "CHECK > 0"
        numeric preco_unitario
        numeric subtotal
        varchar observacao
    }

    os_pecas {
        uuid id PK
        uuid ordem_servico_id FK
        uuid produto_id FK
        integer quantidade "CHECK > 0"
        numeric preco_unitario
        numeric custo_unitario_momento
        numeric subtotal
        boolean estoque_baixado "Controla baixa na entrada em manutencao"
    }

    os_historico_status {
        uuid id PK
        uuid ordem_servico_id FK
        varchar status_anterior
        varchar status_novo
        uuid usuario_id FK
        text observacao
        timestamptz criado_em
    }

    categorias_financeiras {
        uuid id PK
        varchar nome UK
        varchar tipo "RECEITA | DESPESA"
        boolean ativo
    }

    lancamentos_financeiros {
        uuid id PK
        uuid categoria_financeira_id FK
        varchar tipo "RECEITA | DESPESA"
        varchar origem "COMPRA | VENDA | OS | MANUAL"
        varchar descricao
        integer numero_parcela
        integer total_parcelas
        numeric valor_original "NUMERIC(12,2) > 0"
        numeric valor_pago
        date data_competencia
        date data_vencimento
        date data_pagamento
        varchar forma_pagamento
        varchar status "PENDENTE | PAGO | CANCELADO"
        uuid compra_id FK
        uuid venda_id FK
        uuid ordem_servico_id FK
        uuid usuario_id FK
        uuid baixado_por_id FK
        timestamptz criado_em
    }
```

---

## 3. Especificação das Entidades e Restrições (`CHECK` / `FK`)

*(Todas as tabelas possuem `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`)*

### 3.1 Autenticação e Cadastros Mestres (7 tabelas)

| Tabela | Papel | Principais Regras de Integridade no Banco |
| :--- | :--- | :--- |
| **`usuarios`** | Identidades autenticadas via Google OAuth e controle RBAC. | `email UNIQUE NOT NULL`; `CHECK (perfil IN ('ADMIN', 'GERENTE', 'ATENDENTE', 'MECANICO'))`. |
| **`clientes`** | Clientes de varejo e proprietários de bicicletas da oficina. | `cpf_cnpj UNIQUE` (permite `NULL` para cadastro simplificado, mas impede duplicidade quando informado). |
| **`bicicletas_clientes`** | Frota de bicicletas vinculada aos clientes para histórico de revisões. | `cliente_id UUID NOT NULL REFERENCES clientes(id)` (`RN-CAD-03`). |
| **`fornecedores`** | Parceiros comerciais de reposição de mercadorias e insumos. | `cnpj_cpf UNIQUE NOT NULL`. |
| **`categorias_produto`** | Agrupamento analítico de itens (ex.: *Bicicletas*, *Freios*, *Transmissão*, *Insumos*). | `nome UNIQUE NOT NULL`. |
| **`produtos`** | Catálogo unificado de mercadorias/peças (`REVENDA`) e consumíveis (`INSUMO_OFICINA`). | `sku UNIQUE NOT NULL`; `CHECK (estoque_atual >= 0)`; `CHECK (estoque_minimo >= 0)`; `CHECK ((tipo_item = 'REVENDA' AND preco_venda > 0) OR (tipo_item = 'INSUMO_OFICINA' AND preco_venda IS NULL))`. |
| **`servicos`** | Catálogo de mão de obra da oficina (com tempo estimado para SLA). | `codigo UNIQUE NOT NULL`; `CHECK (preco_base > 0)`. |

---

### 3.2 Compras e Estoque (3 tabelas)

| Tabela | Papel | Principais Regras de Integridade no Banco |
| :--- | :--- | :--- |
| **`compras`** | Cabeçalho do pedido de compra e controle de recebimento. | `codigo UNIQUE NOT NULL` (`CP-AAAA-NNNN`); `CHECK (status IN ('ABERTA', 'RECEBIDA', 'CANCELADA'))`; `CHECK (valor_total > 0)`. |
| **`itens_compra`** | Itens adquiridos no pedido de compra. | `CHECK (quantidade > 0 AND custo_unitario > 0)`. |
| **`movimentacoes_estoque`** | Livro-razão (*ledger*) imutável de entradas, saídas, consumo de bancada, ajustes e estornos. | `CHECK (quantidade > 0)`; `CHECK (saldo_anterior >= 0 AND saldo_posterior >= 0)`; FKs `UUID` explícitas opcionais (`compra_id`, `venda_id`, `ordem_servico_id`) garantindo rastreabilidade até o documento gerador. |

---

### 3.3 Vendas — Varejo / Balcão (2 tabelas)

| Tabela | Papel | Principais Regras de Integridade no Banco |
| :--- | :--- | :--- |
| **`vendas`** | Orçamentos e vendas concluídas no PDV/balcão. | `codigo UNIQUE NOT NULL` (`VD-AAAA-NNNN`); `CHECK (status IN ('ORCAMENTO', 'CONCLUIDA', 'CANCELADA'))`; `CHECK (valor_total > 0 AND desconto >= 0)`; `CHECK (numero_parcelas >= 1)`. Se `numero_parcelas > 1` ou forma a prazo, exige `cliente_id IS NOT NULL`. |
| **`itens_venda`** | Produtos vendidos em cada orçamento/venda. | Congela `preco_unitario` e `custo_unitario_momento` no faturamento para apuração de CMV e margem bruta histórica na 2ª VA. |

---

### 3.4 Operacional — Oficina / Ordens de Serviço (4 tabelas)

| Tabela | Papel | Principais Regras de Integridade no Banco |
| :--- | :--- | :--- |
| **`ordens_servico`** | Ciclo ponta a ponta da manutenção da bicicleta. | `codigo UNIQUE NOT NULL` (`OS-AAAA-NNNN`); FKs `UUID` obrigatórias para `cliente_id`, `bicicleta_id`, `mecanico_id` e `aberto_por_id`. `entregue_por_id` preenchido no fechamento (`ENTREGUE`). Guarda timestamps-chave (`criado_em`, `aprovada_em`, `pronta_em`, `entregue_em`) e `previsao_entrega`. |
| **`os_servicos`** | Serviços de mão de obra vinculados à OS. | `CHECK (quantidade > 0 AND preco_unitario > 0)`. |
| **`os_pecas`** | Peças unitárias (`REVENDA`) aplicadas na bicicleta durante a OS. | Flag `estoque_baixado BOOLEAN`: nasce `FALSE` no orçamento, vira `TRUE` quando a peça sai do estoque em `EM_MANUTENCAO`, evitando dupla baixa ou erro em estornos. |
| **`os_historico_status`** | Trilha de auditoria de todas as transições de status da OS. | Registro imutável (*append-only*) para cálculo exato de tempo em cada etapa (diagnóstico, espera de aprovação, bancada e retirada) no BI da 2ª VA. |

---

### 3.5 Financeiro (2 tabelas)

| Tabela | Papel | Principais Regras de Integridade no Banco |
| :--- | :--- | :--- |
| **`categorias_financeiras`** | Plano de contas simplificado (Receitas de Venda/OS, Compra de Estoque, Aluguel, Energia, Pessoal etc.). | `CHECK (tipo IN ('RECEITA', 'DESPESA'))`. |
| **`lancamentos_financeiros`** | Tabela unificada de **Contas a Pagar**, **Contas a Receber** e **Fluxo de Caixa**. | `CHECK (origem IN ('COMPRA', 'VENDA', 'OS', 'MANUAL'))`; `CHECK` de exclusividade mútua nas FKs `UUID` (`compra_id`, `venda_id`, `ordem_servico_id`) conforme `origem`; separa `data_competencia`, `data_vencimento` e `data_pagamento` e preserva `valor_original` separado de `valor_pago`. |

---

## 4. Decisões Técnicas de Modelagem (Destaques para a Documentação da 1ª VA)

1. **`UUID` Nativo + Códigos Amigáveis de Negócio (`RN-GER-04`):**
   Todas as tabelas utilizam `UUID` (`gen_random_uuid()`) como chave primária e estrangeira, eliminando vazamento de volume sequencial interno e conflitos de *sequence* em *seeds* de dados. Na interface e nos PDFs, o atendimento utiliza códigos legíveis indexados (`CP-2026-0001`, `VD-2026-0001`, `OS-2026-0001`, `SKU`).
2. **Chaves Estrangeiras Explícitas em vez de ID Polimórfico Solto:**
   Em `lancamentos_financeiros` e `movimentacoes_estoque`, em vez de uma coluna genérica sem constraint, utilizamos FKs `UUID` reais (`compra_id`, `venda_id`, `ordem_servico_id`) combinadas com `CHECK` constraint. Isso impede registros órfãos no PostgreSQL e simplifica `JOINs` analíticos na 2ª VA.
3. **Status `ATRASADO` Calculado Dinamicamente (Zero Estado Obsoleto):**
   No banco, o título financeiro armazena `PENDENTE`, `PAGO` ou `CANCELADO`. A condição **"Vencido / Em Atraso"** (`RN-FIN-04`) é derivada em tempo real na consulta/view (`status = 'PENDENTE' AND data_vencimento < CURRENT_DATE`), eliminando a necessidade de rotinas agendadas (*cron jobs*) à meia-noite para atualizar títulos vencidos.
4. **Congelamento de Custo (`custo_unitario_momento`) para o BI:**
   Como `produtos.custo_medio` muda a cada nova compra (`RN-CMP-03`), gravar `custo_unitario_momento` em `itens_venda` e `os_pecas` preserva a margem real de cada venda/OS na data em que ela ocorreu.
5. **Controle `estoque_baixado` em `os_pecas`:**
   Permite que o mecânico/atendente monte o orçamento da OS sem travar o estoque, realize a baixa exatamente na entrada em `EM_MANUTENCAO`, adicione peças extras durante o reparo baixando apenas o item novo e, em caso de cancelamento, estorne exclusivamente o que de fato saiu da prateleira.
