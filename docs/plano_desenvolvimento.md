# Plano de Desenvolvimento Incremental — ERP Horizonte Bikes

**Objetivo:** Construir, testar e publicar o ERP + BI de forma incremental, sem retrabalho, garantindo que cada módulo esteja 100% validado antes de avançar ao próximo.

---

## Metodologia de Execução por Fase (Ritual de Qualidade)

Para cada fase abaixo, seguiremos sempre a mesma ordem disciplinada:
1. **Backend & Regras Primeiro (`schemas → repositories → services`):** toda lógica de domínio e transação atômica nasce desacoplada do Streamlit.
2. **Testes Automatizados (`pytest`):** validação das regras de negócio, casos de borda (estoque insuficiente, descontos acima da alçada, centavos em parcelamentos, RBAC) antes da tela.
3. **Design Intencional (`anti-ai-design`):** antes de gerar código de interface (`src/ui/`), propomos a estrutura visual da tela respeitando `.agents/skills/anti-ai-design/SKILL.md`.
4. **Teste Integrado Manual & Commit:** validação no navegador com banco real (Supabase) + `pytest` 100% verde antes de iniciar a próxima fase.

---

## Roadmap em 9 Fases (Fases 0–7: 1ª VA | Fase 8: 2ª VA)

```mermaid
flowchart LR
    F0["Fase 0\nBanco & ORM"] --> F1["Fase 1\nAuth Google, RBAC\n& Shell UI"]
    F1 --> F2["Fase 2\nCadastros\nMestres"]
    F2 --> F3["Fase 3\nEstoque, Base Fin.\n& Compras"]
    F3 --> F4["Fase 4\nVendas (PDV)\n& PDF"]
    F4 --> F5["Fase 5\nOficina (OS)\n& PDF"]
    F5 --> F6["Fase 6\nFinanceiro\nCompleto"]
    F6 --> F7["Fase 7\nMassa Histórica,\nDeploy & Doc 1ª VA"]
    F7 --> F8["Fase 8\nViews Analíticas,\nBI & Doc 2ª VA"]
```

---

### Fase 0 — Fundação de Banco de Dados e Camada ORM
* **Escopo:**
  * Criar `sql/001_schema.sql` com as 18 tabelas (`UUID`, `FOREIGN KEY`, `CHECK` constraints e índices de performance).
  * Criar `sql/002_seed_base.sql` com categorias iniciais de produtos e plano de contas financeiro (`categorias_financeiras`).
  * Configurar conexão segura com o Supabase Pooler em `src/config/database.py`.
  * Implementar todos os modelos `SQLAlchemy 2.0` em `src/models/`.
* **Critério de Pronto (DoD):** Tabelas criadas no Supabase e `pytest` validando conexão, criação de sessão e rollback transacional.

---

### Fase 1 — Autenticação Google, RBAC e Shell Visual da Aplicação
* **Escopo:**
  * Configurar Google OAuth 2.0 (`st.login` / `st.logout` / `st.user`) e sincronização com a tabela `usuarios`.
  * Implementar `usuario_service` com verificação dos 4 perfis (`ADMIN`, `GERENTE`, `ATENDENTE`, `MECANICO`) e tela de **Gestão de Usuários** exclusiva de `ADMIN` *(garantindo acesso fluido para avaliação do professor)*.
  * Definir paleta, tipografia e layout base (`anti-ai-design`) e estruturar `app.py` com `st.navigation` filtrando rotas dinamicamente conforme o perfil logado.
* **Critério de Pronto (DoD):** Login Google operacional, menu lateral adaptando-se aos 4 perfis e bloqueio de permissão testado via `pytest`.

---

### Fase 2 — Módulo de Cadastros Mestres
* **Escopo:**
  * Implementar CRUD completo (com inativação lógica `ativo = FALSE` — `RN-CAD-01`) para:
    1. **Categorias e Produtos/Insumos** (`SKU`, distinção `REVENDA` vs. `INSUMO_OFICINA`, localização física, estoque mínimo e ocultação de `custo_medio` para Balcão/Oficina).
    2. **Serviços da Oficina** (código, preço base e tempo estimado em minutos).
    3. **Fornecedores** (acesso restrito a `GERENTE` e `ADMIN`).
    4. **Clientes e Bicicletas dos Clientes** (vínculo obrigatório `cliente_id`).
* **Critério de Pronto (DoD):** Todos os cadastros operando no navegador, validações de unicidade/valores positivos testadas no `pytest` e inativação preservando registros históricos.

---

### Fase 3 — Motor de Estoque, Base Financeira e Módulo de Compras
*(Agrupados estrategicamente porque **Compras** abastece o estoque real da loja e já valida a primeira integração tripla: Compra → Estoque + Financeiro).*
* **Escopo:**
  * **Motor de Estoque (`estoque_service`):** gravação obrigatória no livro-razão (`movimentacoes_estoque`), cálculo de custo médio ponderado, trava de saldo negativo (`RN-EST-01`), **Ajuste Manual Auditado** (`GERENTE`/`ADMIN`) e **Requisição de Insumo para Bancada (`CONSUMO_OFICINA`)** (`MECANICO`/`GERENTE`/`ADMIN`).
  * **Motor de Títulos (`financeiro_service` base):** geração precisa de `1..N` parcelas com `Decimal` (sem perda de centavos na divisão).
  * **Módulo de Compras (`compra_service` + UI):** criação de pedido (`ABERTA`), recebimento atômico (`RECEBIDA` → soma estoque + atualiza custo médio + gera Contas a Pagar) e estorno (`RN-CMP-04`).
  * **Tela de Estoque:** visão geral de saldos, destaque de **Estoque Crítico**, extrato completo do livro-razão e modais de Ajuste / Consumo de Bancada.
* **Critério de Pronto (DoD):** Receber compra real, conferir cálculo exato do custo médio, ver parcelas geradas no banco, testar baixa de insumo `CONSUMO_OFICINA` e validar tudo no `pytest`.

---

### Fase 4 — Módulo de Vendas (Varejo / Balcão) e Comprovante PDF
* **Escopo:**
  * Implementar `venda_service`: ciclo `ORCAMENTO → CONCLUIDA | CANCELADA`, atribuição de `vendedor_id` (usuário logado por padrão, ou selecionável dentre vendedores ativos quando operado por `GERENTE`/`ADMIN` — `RN-VEN-06`), cliente opcional à vista e obrigatório a prazo (`RN-VEN-02`), alçada de desconto (`10%` `ATENDENTE` / `30%` `GERENTE` e `ADMIN`), bloqueio de itens `INSUMO_OFICINA`, faturamento atômico (`SAIDA_VENDA` + congelamento de `custo_unitario_momento` + Contas a Receber) e cancelamento com estorno (`ESTORNO_VENDA`).
  * Implementar gerador de **Comprovante de Venda em PDF** (`fpdf2`) exibindo código `VD-AAAA-NNNN`.
  * Construir tela de PDV / Orçamentos / Histórico de Vendas.
* **Critério de Pronto (DoD):** Orçar e faturar vendas à vista e parceladas, validar bloqueio quando `qtd > estoque`, emitir PDF e testar estorno completo recompondo saldo e cancelando financeiro.

---

### Fase 5 — Módulo Operacional: Oficina (Ordens de Serviço) e PDF
* **Escopo:**
  * Implementar `os_service` com máquina de estados completa (`ABERTA → AGUARDANDO_APROVACAO → EM_MANUTENCAO → PRONTA → ENTREGUE | CANCELADA`):
    * Baixa imediata das peças (`SAIDA_OS` + `estoque_baixado = TRUE`) ao entrar em `EM_MANUTENCAO` (`RN-OFI-03`).
    * Exigência mínima de 1 serviço para avançar a `PRONTA` (`RN-OFI-04`).
    * Segregação de funções: `MECANICO` avança até `PRONTA`; apenas `ATENDENTE`, `GERENTE` ou `ADMIN` realizam a entrega/faturamento `ENTREGUE` (`RN-OFI-05`).
    * Gravação automática em `os_historico_status` em cada transição para SLA (`RN-OFI-06`).
  * Implementar **Comprovante / Ordem de Serviço em PDF** (`fpdf2`) com código `OS-AAAA-NNNN`.
  * Construir tela da Oficina otimizada para recepção e bancada.
* **Critério de Pronto (DoD):** Fluxo completo testado alternando entre perfis `ATENDENTE` e `MECANICO`, conferindo estoque, financeiro, logs de SLA e PDF.

---

### Fase 6 — Módulo Financeiro Completo *(Peso: 20% da 1ª VA)*
* **Escopo:**
  * Completar `financeiro_service`: despesas e receitas avulsas (`origem = 'MANUAL'`, ex.: aluguel, energia, folha — `RN-FIN-02`), liquidação/baixa de títulos (`PENDENTE → PAGO` com registro de `valor_pago`, `data_pagamento` e `baixado_por_id` — `RN-FIN-03`), proteção de títulos operacionais (`RN-FIN-05`) e identificação dinâmica de títulos **Vencidos / Em Atraso** (`RN-FIN-04`).
  * Construir painel completo do **Módulo Financeiro**: Contas a Pagar, Contas a Receber, Lançamentos Avulsos e **Fluxo de Caixa (Realizado vs. Projetado)**.
* **Critério de Pronto (DoD):** Conciliação exata entre Compras, Vendas, OS e Despesas Manuais refletida no Fluxo de Caixa + cobertura `pytest`.

---

### Fase 7 — População Histórica, Deploy no Streamlit Cloud e Entrega da 1ª VA
* **Escopo:**
  * Criar script de carga operacional realista executando pelos próprios `services` (gerando histórico de vários meses de compras, vendas, OS com tempos variados de SLA, consumo de insumos e movimentações financeiras — preparando terreno sólido para análises temporais na 2ª VA).
  * Publicar no **Streamlit Community Cloud**, configurar *Secrets* de produção e URL de callback do Google OAuth.
  * Validar login externo (simulando o acesso do professor) e consolidar o **Documento Técnico da 1ª VA** (Seção 9.4.2 do edital).
* **Critério de Pronto (DoD):** URL pública funcionando sem erros críticos, fluxo ponta a ponta demonstrável ao vivo e documentação técnica finalizada.

---

### Fase 8 — Business Intelligence, Dashboards e Entrega da 2ª VA
* **Escopo:**
  * Criar camada de **Modelagem Analítica** no PostgreSQL (`sql/003_views_bi.sql`) consumindo exclusivamente os dados transacionais gerados pelo ERP.
  * Implementar KPIs e visualizações interativas (`Pandas` + `Plotly`):
    * Receita e Margem Bruta: **Loja (Vendas) vs. Oficina (OS)**.
    * **Desempenho da Equipe (Comercial & Oficina):** faturamento, ticket médio, taxa de conversão de orçamentos e nível médio de desconto por vendedor (`vendedor_id`); volume de OS, receita de serviços e **eficiência de bancada** (tempo real vs. `tempo_estimado_min`) por mecânico (`mecanico_id`), além de recepções/entregas por atendente *(foco analítico de gestão, sem folha de comissão na 1ª VA)*.
    * **SLA da Oficina** (tempo médio de aprovação, bancada e entrega) e gargalos de etapa.
    * **Giro de Estoque**, Curva ABC, itens em ponto de reposição e **Custo de Insumos de Bancada por OS** (detecção de desperdício).
    * **Saúde Financeira:** Fluxo de Caixa mensal (entradas x saídas), despesas operacionais e taxa de inadimplência.
  * Elaborar o **Documento Analítico da 2ª VA** (descrição dos indicadores, interpretação dos dados reais, identificação de gargalos/tendências e recomendações gerenciais — Seção 10.3.3 do edital).
* **Critério de Pronto (DoD):** Dashboard integrado à navegação para `GERENTE` e `ADMIN`, filtros temporais responsivos sobre o Supabase e relatório analítico concluído.
