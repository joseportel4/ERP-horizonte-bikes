# Regras de Negócio e Fluxos entre Módulos — ERP Horizonte Bikes

**Disciplina:** Sistemas de Informação e Tecnologias (UFAPE — 2026.2)  
**Domínio:** Bike Shop (Varejo de bicicletas, peças e acessórios) + Oficina Especializada (Manutenção e Revisão)

---

## 1. Contextualização Organizacional

A **Horizonte Bikes** atua em duas frentes operacionais complementares e integradas:
1. **Loja (Varejo / Balcão):** comercialização de bicicletas novas, componentes, peças de reposição e acessórios.
2. **Oficina (Operacional / Serviços):** recepção de bicicletas de clientes para diagnóstico, revisões preventivas, reparos corretivos e montagem, consumindo tanto **mão de obra (serviços)** quanto **peças/insumos do estoque**.

Toda operação comercial ou técnica alimenta de forma integrada o **Estoque** e o **Financeiro**, construindo uma base histórica rastreável para a camada de **Business Intelligence (2ª VA)**.

---

## 2. Papel de Cada Módulo no Sistema

| Módulo | Papel no ERP | Entidades Principais |
| :--- | :--- | :--- |
| **Autenticação & Acesso** | Identificar usuários via Google OAuth, controlar permissões por perfil e auditar autoria das operações. | `usuarios` |
| **Cadastro** | Manter os dados mestres compartilhados por todos os setores da empresa. | `clientes`, `bicicletas_clientes`, `fornecedores`, `categorias_produto`, `produtos`, `servicos` |
| **Compras** | Registrar pedidos de reposição junto aos fornecedores e processar a entrada de mercadorias. | `compras`, `itens_compra` |
| **Estoque** | Controlar saldos disponíveis, localização física, alertas de estoque mínimo e razão de movimentações. | `movimentacoes_estoque` *(+ saldo em `produtos`)* |
| **Vendas** | Gerenciar orçamentos e vendas de balcão, emissão de comprovantes e histórico comercial. | `vendas`, `itens_venda` |
| **Operacional (Oficina)** | Controlar o ciclo completo das Ordens de Serviço (OS), diagnóstico, mecânico responsável, peças e serviços executados. | `ordens_servico`, `os_servicos`, `os_pecas`, `os_historico_status` |
| **Financeiro** | Consolidar Contas a Pagar, Contas a Receber, despesas operacionais e Fluxo de Caixa (realizado e projetado). | `categorias_financeiras`, `lancamentos_financeiros` |
| **BI / Dashboard (2ª VA)** | Transformar os registros transacionais em KPIs financeiros, comerciais, de estoque e de SLA da oficina. | Views analíticas (`vw_*`) sobre as tabelas do ERP |

---

## 3. Fluxo de Integração entre Módulos

```mermaid
flowchart TB
    Auth["Autenticação Google & Perfis\n(Rastreabilidade em todas as ações)"]
    Cad["Módulo de Cadastros\n(Clientes, Bikes, Fornecedores, Produtos, Serviços)"]

    Cmp["Módulo de Compras\n(Pedidos e Recebimento)"]
    Est["Módulo de Estoque\n(Saldos, Localização e Movimentações)"]
    Ven["Módulo de Vendas\n(Orçamentos e Vendas de Balcão)"]
    Ofi["Módulo Operacional — Oficina\n(Ordens de Serviço / Manutenção)"]
    Fin["Módulo Financeiro\n(Contas a Pagar, Contas a Receber, Fluxo de Caixa)"]
    BI["Módulo Analítico — BI (2ª VA)\n(KPIs, Séries Temporais e Apoio à Decisão)"]

    Auth -.->|"usuario_id + perfil"| Cmp & Est & Ven & Ofi & Fin
    Cad --> Cmp & Ven & Ofi

    Cmp -->|"+ Entrada de mercadorias"| Est
    Cmp -->|"+ Contas a Pagar (Despesa)"| Fin

    Ven -->|"- Baixa de produtos vendidos"| Est
    Ven -->|"+ Contas a Receber (Receita Loja)"| Fin

    Ofi -->|"- Baixa de peças aplicadas"| Est
    Ofi -->|"+ Contas a Receber (Receita Oficina)"| Fin

    Est & Ven & Ofi & Cmp & Fin -->|"Dados históricos imutáveis"| BI
```

### Matriz de Impacto das Operações Integradas

| Evento Disparador | Módulo de Origem | Impacto no Estoque | Impacto no Financeiro | Impacto Analítico (2ª VA) |
| :--- | :--- | :--- | :--- | :--- |
| **Recebimento de Compra** | Compras | Gera `ENTRADA_COMPRA`, soma saldo do produto e atualiza custo médio. | Gera `1..N` parcelas em Contas a Pagar (`DESPESA`, origem `COMPRA`). | Histórico de custos de reposição, volume por fornecedor e saídas de caixa. |
| **Faturamento de Venda** | Vendas | Valida saldo, gera `SAIDA_VENDA` e reduz saldo do produto. | Gera `1..N` parcelas em Contas a Receber (`RECEITA`, origem `VENDA`). | Receita de varejo, ticket médio, margem bruta por item e curva ABC. |
| **Aprovação / Manutenção de OS** | Oficina (Operacional) | Valida saldo, gera `SAIDA_OS` das peças aplicadas e reduz saldo. | *(Aguarda conclusão/entrega para faturar).* | Consumo técnico de peças na oficina e tempo em bancada. |
| **Entrega / Fechamento de OS** | Oficina (Operacional) | Consolidado nas peças aplicadas na OS. | Gera `1..N` parcelas em Contas a Receber (`RECEITA`, origem `OS`). | Receita de serviços vs. peças, SLA da oficina e produtividade por mecânico. |
| **Requisição de Insumo p/ Bancada** | Estoque / Oficina | Valida saldo, gera `CONSUMO_OFICINA` (embalagem fechada) e reduz saldo. | Sem cobrança avulsa *(custo absorvido na mão de obra)*. | Custo real de insumos da oficina no período e detecção de desperdício por nº de OS. |
| **Cancelamento / Estorno** | Compras, Vendas ou Oficina | Gera movimentação inversa (`ESTORNO_*`) recompondo o saldo. | Marca títulos pendentes como `CANCELADO` (ou gera lançamento de estorno se pago). | Taxa de cancelamento e preservação integral da trilha de auditoria. |
| **Liquidação de Título** | Financeiro | Sem impacto. | Muda título de `PENDENTE` para `PAGO`, gravando `data_pagamento` e valor pago. | Fluxo de Caixa realizado vs. projetado e índice de inadimplência. |

---

## 4. Catálogo de Regras de Negócio

### 4.1 Autenticação, Controle de Acesso e Auditoria (`RN-AUTH`)

* **RN-AUTH-01 — Login Obrigatório via Google com Vínculo Prévio:** Nenhuma funcionalidade do ERP pode ser acessada sem autenticação válida via Google OAuth 2.0 / OIDC **e** vínculo prévio ativo na tabela `usuarios` (criado diretamente no banco de dados ou pré-cadastrado na Gestão de Usuários). Contas Google não cadastradas têm o acesso bloqueado (sem criação automática de registro), recebendo aviso de que a conta não está vinculada e orientação para solicitar acesso à gestão. No primeiro login de um colaborador pré-cadastrado, o sistema vincula seu identificador OIDC (`google_sub`) e registra `ultimo_login_em`.
* **RN-AUTH-02 — Controle de Acesso Baseado em Perfil e Segregação de Funções (RBAC):** Os perfis refletem os três níveis organizacionais de Sistemas de Informação (Estratégico, Tático/Gerencial e Operacional):
  * `ADMIN` *(Diretoria / Proprietário — Nível Estratégico e Governança)*: acesso irrestrito a todos os módulos e ao BI, sendo o **único perfil autorizado a gerenciar usuários e perfis de acesso** (`usuarios`).
  * `GERENTE` *(Back-office Administrativo-Financeiro — Nível Tático/Gerencial)*: acesso completo à retaguarda do negócio — **Compras** (fornecedores e custos), **Gestão de Estoque** (cadastro de produtos, formação de preços e ajustes manuais), **Financeiro completo** (Contas a Pagar, Contas a Receber, despesas avulsas e Fluxo de Caixa), **BI / Dashboard**, além de alçada para descontos especiais e estornos/cancelamentos. Não gerencia permissões de usuários.
  * `ATENDENTE` *(Frente de Loja / Comercial — Nível Operacional)*: cadastro de Clientes e Bicicletas, operação de **Vendas** (orçamentos e faturamento de balcão), **abertura e entrega/faturamento (`ENTREGUE`) de Ordens de Serviço**, e consulta de saldo/preço de venda no Estoque. Não visualiza preços de custo e não acessa os módulos de Compras, Financeiro (alimentado automaticamente nos bastidores ao concluir Venda/OS) nem BI.
  * `MECANICO` *(Bancada Técnica — Nível Operacional)*: atuação técnica exclusiva nas **Ordens de Serviço** (diagnóstico, inclusão de serviços/peças e execução até o status `PRONTA`), requisição de insumos fechados para uso na bancada (`CONSUMO_OFICINA`), consulta de Clientes, cadastro e edição técnica de Bicicletas de clientes ativos (sem permissão para inativar clientes ou bicicletas) e consulta técnica de Estoque/Serviços. Por segregação de funções, não realiza entrega financeira (`ENTREGUE`) nem acessa Vendas, Compras, Fornecedores, Financeiro ou BI.

  | Módulo / Ação | `ADMIN` | `GERENTE` | `ATENDENTE` | `MECANICO` |
  | :--- | :---: | :---: | :---: | :---: |
  | **Gestão de Usuários e Perfis** | Total | — | — | — |
  | **Cadastros (Clientes e Bikes)** | Total | Total | Criar / Editar / Inativar | Consultar Clientes + Cadastrar/Editar Bike *(sem inativar)* |
  | **Cadastros (Fornecedores)** | Total | Total | — | — |
  | **Cadastros (Produtos, Preços, Serviços)** | Total | Total | Consulta (sem custo) | Consulta técnica (sem custo) |
  | **Compras (Pedidos e Recebimento)** | Total | Total | — | — |
  | **Estoque (Saldos / Ajustes Manuais)** | Total | Total | Consulta de saldo | Consulta + Baixa `CONSUMO_OFICINA` |
  | **Vendas (Orçamento / Venda Balcão)** | Total | Total (+ Estorno/Desc. extra) | Criar e Faturar | — |
  | **Oficina — Abertura e Entrega/Cobrança (`ENTREGUE`)** | Total | Total | Sim | — |
  | **Oficina — Diagnóstico, Peças e Execução (`PRONTA`)** | Total | Total | Acompanhamento | Sim |
  | **Financeiro (Pagar, Receber, Despesas, Caixa)** | Total | Total | — *(automático via Venda/OS)* | — |
  | **BI / Dashboard (2ª VA)** | Total | Total | — | — |

* **RN-AUTH-03 — Rastreabilidade Obrigatória:** Toda operação transacional deve gravar o identificador do usuário autenticado (`usuario_id`) e data/hora exata (`timestamp`), permitindo auditar quem executou cada ação.

---

### 4.2 Cadastros Base (`RN-CAD`)

* **RN-CAD-01 — Exclusão Lógica (Inativação):** Entidades cadastrais (`clientes`, `bicicletas_clientes`, `fornecedores`, `produtos`, `servicos`, `usuarios`) que possuam qualquer vínculo histórico **não podem sofrer `DELETE` físico**. A remoção ocorre via flag `ativo = FALSE`, ocultando o item em novas operações sem quebrar o histórico nem as análises da 2ª VA.
* **RN-CAD-02 — Unicidade e Validação Matemática de Documentos:**
  * `produtos.sku` e `servicos.codigo` devem ser únicos (normalizados em maiúsculas).
  * `clientes.cpf_cnpj` (opcional, porém único quando informado) e `fornecedores.cnpj_cpf` (obrigatório e único) passam por **cálculo matemático real dos dígitos verificadores (módulo 11)** para CPF (11 dígitos) e CNPJ (14 dígitos), bloqueando sequências repetidas e armazenando o documento em máscara canônica (`000.000.000-00` ou `00.000.000/0000-00`).
  * `usuarios.email` deve ser único.
* **RN-CAD-03 — Vínculo Cliente–Bicicleta e Alçadas:** Toda bicicleta cadastrada deve pertencer obrigatoriamente a um cliente ativo (`cliente_id NOT NULL`), permitindo rastrear o histórico de manutenções ao longo do tempo. O perfil `MECANICO` pode cadastrar novas bicicletas e atualizar seus dados técnicos, enquanto a inativação/reativação de bicicletas e o gerenciamento de clientes competem exclusivamente a `ATENDENTE`, `GERENTE` e `ADMIN`.
* **RN-CAD-04 — Natureza do Item (`REVENDA` vs. `INSUMO_OFICINA`), Valores Positivos e Blindagem de Saldo/Custo:**
  * Produtos classificados como `REVENDA` (bicicletas, peças unitárias e acessórios comercializados no balcão ou aplicados individualmente em OS) devem possuir `preco_venda > 0`.
  * Produtos classificados como `INSUMO_OFICINA` (graxas, óleos a granel, desengraxantes, fluidos de bancada) são comprados e estocados por **embalagem fechada** (ex.: pote, frasco, galão), não possuem preço de venda (`preco_venda IS NULL`) e ficam **bloqueados para venda no balcão ou inclusão unitária em `os_pecas`**.
  * O cadastro e a edição cadastral de itens **nunca alteram `estoque_atual` nem `custo_medio`** (todo item nasce zerado e só sofre alteração de saldo/custo por meio de Compras ou Movimentações de Estoque auditadas — `RN-EST-02`).
  * Preços base de serviços devem ser `> 0` e o estoque mínimo de qualquer item deve ser `>= 0`.

---

### 4.3 Compras (`RN-CMP`)

* **RN-CMP-01 — Estados da Compra:** Uma compra possui os status `ABERTA` (pedido registrado aguardando entrega), `RECEBIDA` (mercadoria conferida e integrada) ou `CANCELADA` (permitindo tanto registrar o pedido em aberto para conferência posterior quanto confirmar o recebimento imediato no ato do lançamento).
* **RN-CMP-02 — Composição Mínima:** Todo pedido de compra exige um fornecedor ativo e pelo menos 1 item ativo com `quantidade > 0` e `custo_unitario > 0`.
* **RN-CMP-03 — Recebimento Integrado Atômico:** Ao confirmar o recebimento (`ABERTA → RECEBIDA`), o sistema executa em uma única transação de banco de dados:
  1. Cria registros de entrada em `movimentacoes_estoque` (`ENTRADA_COMPRA`) e incrementa `produtos.estoque_atual`.
  2. Atualiza o `custo_medio` do produto pela fórmula do custo médio ponderado:
     $$\text{Novo Custo} = \frac{(\text{Saldo Atual} \times \text{Custo Atual}) + (\text{Qtd Comprada} \times \text{Custo Compra})}{\text{Saldo Atual} + \text{Qtd Comprada}}$$
  3. Gera automaticamente `1..N` parcelas em `lancamentos_financeiros` (`tipo = 'DESPESA'`, `origem = 'COMPRA'`, `status = 'PENDENTE'`) com divisão exata de centavos (eventual resíduo na 1ª parcela) e respectivas datas de vencimento.
* **RN-CMP-04 — Imutabilidade Pós-Recebimento e Estorno Sincronizado:** Compras com status `RECEBIDA` não podem ser editadas. Correções exigem cancelamento/estorno (`GERENTE` ou `ADMIN` com justificativa), permitido apenas se houver saldo suficiente em estoque para reverter a entrada de todos os itens (`ESTORNO_COMPRA`). No Financeiro, parcelas `PENDENTE` são marcadas como `CANCELADO` e, caso alguma parcela já esteja liquidada (`PAGO`), o histórico original é preservado (`RN-GER-01`) gerando-se automaticamente um lançamento compensatório de recomposição de caixa vinculado à mesma `compra_id`.

---

### 4.4 Estoque (`RN-EST`)

* **RN-EST-01 — Bloqueio de Saldo Negativo:** Nenhuma saída de estoque (Venda, OS, Consumo de Oficina, Ajuste de Saída ou Estorno de Compra) é permitida caso a quantidade solicitada ultrapasse `produtos.estoque_atual`.
* **RN-EST-02 — Livro Razão Imutável (Ledger):** O saldo de um produto nunca pode ser alterado sem a gravação simultânea de um registro em `movimentacoes_estoque` contendo: tipo da movimentação, quantidade, `saldo_anterior`, `saldo_posterior`, `custo_unitario`, referência da operação de origem, `usuario_id` e `criado_em`.
* **RN-EST-03 — Ajustes Manuais Auditados:** Ajustes de inventário (perda, avaria ou sobra de contagem) são restritos aos perfis `GERENTE` e `ADMIN` e exigem justificativa obrigatória, gerando movimentação `AJUSTE_ENTRADA` ou `AJUSTE_SAIDA`.
* **RN-EST-04 — Alerta de Reposição:** Produtos ativos com `estoque_atual <= estoque_minimo` (tanto itens de `REVENDA` quanto `INSUMO_OFICINA`) são classificados automaticamente como **Estoque Crítico**, destacando-se nas telas de Estoque, Compras e Dashboard.
* **RN-EST-05 — Requisição Interna de Insumos para Bancada (`CONSUMO_OFICINA`):** Insumos de uso contínuo (lubrificantes, graxas, desengraxantes, fluidos) não são fracionados em gramas/mililitros por OS. Quando uma embalagem acaba na bancada e uma nova é aberta, `MECANICO`, `GERENTE` ou `ADMIN` registra a saída da embalagem fechada (`CONSUMO_OFICINA`, restrita exclusivamente a itens com tipo `INSUMO_OFICINA`), gravando `quantidade * custo_medio` para apuração gerencial do custo operacional da oficina na 2ª VA.

---

### 4.5 Vendas — Varejo / Balcão (`RN-VEN`)

* **RN-VEN-01 — Ciclo de Vida Comercial:** A venda opera nos status `ORCAMENTO` (cotação sem reserva/baixa de estoque nem impacto financeiro), `CONCLUIDA` (faturada) ou `CANCELADA` (permitindo tanto salvar e converter um orçamento posteriormente quanto concluir e faturar a venda diretamente no ato do atendimento).
* **RN-VEN-02 — Identificação do Cliente conforme Pagamento:**
  * Vendas com pagamento imediato à vista (`DINHEIRO`, `PIX`, `CARTAO_DEBITO`) exigem parcela única (`1x`) e permitem `cliente_id = NULL` (*Consumidor Final*) ou cliente ativo cadastrado.
  * Vendas a prazo / parceladas (`CARTAO_CREDITO`, `BOLETO`, `CREDIARIO`) exigem obrigatoriamente um **Cliente ativo cadastrado** (`cliente_id NOT NULL`).
* **RN-VEN-03 — Preço de Tabela e Alçada de Desconto:** O preço unitário de cada item parte sempre do `preco_venda` vigente no catálogo (impedindo alteração arbitrária de preço unitário no balcão), concentrando qualquer concessão comercial em `vendas.desconto`. Descontos de até `10%` sobre o subtotal podem ser aplicados por `ATENDENTE`; descontos superiores (limitados a `30%`) exigem perfil `GERENTE` ou `ADMIN`. O total final da venda deve ser sempre `> 0`.
* **RN-VEN-04 — Faturamento Integrado Atômico:** Ao converter/concluir uma venda (`CONCLUIDA`), em transação atômica:
  1. Valida estoque disponível e natureza `REVENDA` de todos os itens (`RN-EST-01` / `RN-CAD-04`).
  2. Deduz `estoque_atual` e grava `SAIDA_VENDA` em `movimentacoes_estoque` (congelando `preco_unitario` e `custo_unitario_momento` no item da venda para cálculo exato de margem no BI, mantendo sigilo de custo para `ATENDENTE`).
  3. Gera os títulos em `lancamentos_financeiros` (`tipo = 'RECEITA'`, `origem = 'VENDA'`): pagamentos à vista imediatos já nascem `PAGO` na data atual; pagamentos a prazo nascem `PENDENTE` conforme o parcelamento exato em `Decimal`.
  4. Disponibiliza a emissão do **Comprovante de Venda em PDF** (`VD-AAAA-NNNN.pdf`).
* **RN-VEN-05 — Cancelamento e Estorno Sincronizado:** Cancelar uma venda `CONCLUIDA` (restrito a `GERENTE` ou `ADMIN`, com justificativa) altera seu status para `CANCELADA`, devolve os itens ao estoque via movimentação `ESTORNO_VENDA` e sincroniza o Financeiro: parcelas `PENDENTE` passam a `CANCELADO` e parcelas já `PAGO` permanecem intactas (`RN-GER-01`), gerando-se automaticamente um lançamento compensatório de saída de caixa (`tipo = 'DESPESA'`, `origem = 'VENDA'`, `status = 'PAGO'`) vinculado à mesma `venda_id`.
* **RN-VEN-06 — Atribuição de Vendedor e Desempenho Comercial:** Toda venda/orçamento registra `vendedor_id` (`NOT NULL`). Por padrão, assume o colaborador autenticado; quando lançada por `GERENTE` ou `ADMIN`, permite selecionar qual `ATENDENTE`/vendedor ativo conduziu o atendimento. Essa associação sustenta KPIs individuais de faturamento, margem defendida, desconto médio concedido e taxa de conversão de orçamentos na 2ª VA *(sem cálculo de folha/comissão automática na 1ª VA)*.

---

### 4.6 Operacional — Oficina / Ordens de Serviço (`RN-OFI`)

* **RN-OFI-01 — Fluxo de Estados da Ordem de Serviço:**
  ```mermaid
  stateDiagram-v2
      [*] --> ABERTA: Recepção da bike
      ABERTA --> AGUARDANDO_APROVACAO: Diagnóstico e orçamento prontos
      AGUARDANDO_APROVACAO --> EM_MANUTENCAO: Cliente aprovou (baixa peças do estoque)
      AGUARDANDO_APROVACAO --> CANCELADA: Cliente recusou orçamento
      EM_MANUTENCAO --> PRONTA: Serviço técnico finalizado
      PRONTA --> ENTREGUE: Retirada e faturamento (gera Financeiro)
      ABERTA --> CANCELADA: Desistência antes do serviço
      EM_MANUTENCAO --> CANCELADA: Cancelamento excepcional (estorna peças)
      PRONTA --> CANCELADA: Estorno excepcional (estorna peças)
      ENTREGUE --> CANCELADA: Estorno completo (estorna peças + financeiro)
  ```
* **RN-OFI-02 — Requisitos de Abertura e Responsável Técnico Único:** Toda OS exige Cliente ativo, Bicicleta ativa vinculada a esse cliente, **1 único Mecânico responsável principal (`mecanico_id`)** e descrição do problema relatado, além de registrar `aberto_por_id` na recepção (restrita a `ATENDENTE`, `GERENTE` ou `ADMIN`) e `entregue_por_id` no fechamento — permitindo avaliar na 2ª VA a produtividade por mecânico e a eficiência real de bancada (`pronta_em - iniciada_manutencao_em` vs. soma de `servicos.tempo_estimado_min`).
* **RN-OFI-03 — Consumo de Peças na Aprovação/Execução (vs. Insumos de Bancada):** Enquanto a OS está em `ABERTA` ou `AGUARDANDO_APROVACAO`, as peças unitárias (`REVENDA`, com preço obtido de `preco_venda`) listadas compõem apenas orçamento (`estoque_baixado = FALSE`). Ao avançar para `EM_MANUTENCAO` (ou ao incluir nova peça durante `EM_MANUTENCAO`), o sistema valida saldo (`RN-EST-01`), realiza a baixa imediata no estoque (`SAIDA_OS`), congela `custo_unitario_momento` e marca `estoque_baixado = TRUE`; caso uma peça já baixada seja retirada durante `EM_MANUTENCAO`, o saldo retorna imediatamente via `ESTORNO_OS`. Já insumos a granel (graxa, óleo, desengraxante) têm seu custo embutido na precificação do Serviço (`servicos.preco_base`) e são baixados por embalagem fechada via `RN-EST-05` (`CONSUMO_OFICINA`).
* **RN-OFI-04 — Requisito de Conclusão Técnica:** Uma OS só pode avançar para `PRONTA` (ação restrita à bancada/gestão) se possuir ao menos **1 serviço (mão de obra)** registrado.
* **RN-OFI-05 — Entrega, Desconto, Faturamento e Estorno da OS:** Ao mudar de `PRONTA` para `ENTREGUE` (ação restrita a `ATENDENTE`, `GERENTE` ou `ADMIN`, vedada ao `MECANICO`), o sistema aplica a alçada de desconto (`10%` `ATENDENTE` / `30%` `GERENTE` e `ADMIN`), consolida `valor_servicos + valor_pecas - desconto > 0`, gera em transação atômica os lançamentos em `lancamentos_financeiros` (`tipo = 'RECEITA'`, `origem = 'OS'`, já `PAGO` à vista ou `PENDENTE` a prazo), registra `entregue_em` e libera o **Comprovante de Ordem de Serviço em PDF** (`OS-AAAA-NNNN.pdf`). Cancelamentos pós-manutenção/entrega exigem alçada de `GERENTE` ou `ADMIN` com justificativa, revertendo peças baixadas (`ESTORNO_OS`) e sincronizando os lançamentos financeiros sem sobrescrever histórico (`RN-GER-01`).
* **RN-OFI-06 — Registro de Histórico de Status (SLA):** Toda mudança de status da OS grava um registro em `os_historico_status` com status anterior, novo status, `usuario_id` e `timestamp`, viabilizando métricas precisas de tempo de diagnóstico, execução e retirada na 2ª VA.

---

### 4.7 Financeiro (`RN-FIN`)

* **RN-FIN-01 — Consolidação Automática e Rastreável:** Todo lançamento automático guarda a `origem` (`COMPRA`, `VENDA`, `OS`) e a respectiva chave estrangeira explícita (`compra_id`, `venda_id` ou `ordem_servico_id`), impedindo receitas ou despesas órfãs das operações.
* **RN-FIN-02 — Lançamentos Operacionais Avulsos:** Despesas gerais da loja/oficina (ex.: aluguel, energia elétrica, água, internet, ferramentas, pró-labore) e outras receitas avulsas são registradas como `origem = 'MANUAL'` exclusivamente por `GERENTE` ou `ADMIN`, exigindo categoria financeira ativa compatível com a natureza (`RECEITA`/`DESPESA`), descrição, valor `> 0` e condição de pagamento (parcelamento `1..N` a vencer ou liquidação imediata à vista em parcela única).
* **RN-FIN-03 — Liquidação (Baixa Financeira):** Ao pagar uma despesa ou receber um título pendente (`PENDENTE → PAGO`), o sistema exige `data_pagamento` (`<= CURRENT_DATE`), `forma_pagamento` e `valor_pago` (`> 0`), gravando `baixado_por_id` e preservando o `valor_original` do título para apuração de eventuais juros, multas ou descontos financeiros.
* **RN-FIN-04 — Classificação Automática de Inadimplência/Atraso:** Todo título com `status = 'PENDENTE'` cuja `data_vencimento` seja anterior à data atual (`CURRENT_DATE`) é tratado e exibido automaticamente como **Vencido / Em Atraso**.
* **RN-FIN-05 — Proteção de Integridade Financeira e Estorno Manual:** Lançamentos gerados por `COMPRA`, `VENDA` ou `OS` não podem ser cancelados ou estornados manualmente na tela financeira; o cancelamento deve partir do estorno da operação de origem para manter Estoque e Financeiro 100% sincronizados. Já lançamentos `MANUAL` cancelam-se quando `PENDENTE` e, quando já `PAGO`, preservam o registro original (`RN-GER-01`) gerando lançamento compensatório inverso.

---

### 4.8 Regras Transversais de Consistência e Dados para BI (`RN-GER`)

* **RN-GER-01 — Proibição de Sobrescrita Destrutiva (Seção 9.3):** Nenhuma transação operacional ou financeira é apagada fisicamente do PostgreSQL. O histórico completo de compras, vendas, movimentações de estoque, mudanças de status de OS e fluxo financeiro é preservado integralmente.
* **RN-GER-02 — Transações Atômicas (`ACID`):** Qualquer ação que envolva mais de uma tabela/módulo deve executar sob `COMMIT`/`ROLLBACK` único; se o lançamento financeiro falhar, a baixa de estoque é revertida automaticamente (e vice-versa).
* **RN-GER-03 — Precisão Decimal:** Todos os campos monetários utilizam tipo exato (`NUMERIC(12,2)` no PostgreSQL e `Decimal` no Python), eliminando divergências de centavos em parcelamentos e somatórios financeiros.
* **RN-GER-04 — Identificadores `UUID` Internos e Códigos Amigáveis Externos:** Todas as chaves primárias e estrangeiras das tabelas utilizam `UUID` nativo (`gen_random_uuid()`), evitando enumeração sequencial e conflitos de *sequence* em *seeds* e migrações. Para atendimento no balcão, oficina e emissão de PDFs, os documentos e cadastros operam com códigos curtos únicos (`produtos.sku`, `servicos.codigo`, `compras.codigo` ex.: `CP-2026-0001`, `vendas.codigo` ex.: `VD-2026-0001` e `ordens_servico.codigo` ex.: `OS-2026-0001`).
