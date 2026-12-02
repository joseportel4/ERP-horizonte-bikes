# GEMINI.md — Guia de Contexto e Arquitetura (ERP Horizonte Bikes)

Este arquivo define o contexto, a arquitetura, as restrições técnicas e as regras inegociáveis do projeto **Horizonte Bikes — ERP & BI** para orientar agentes de IA e desenvolvedores.

## 1. Visão Geral do Projeto

- **Domínio:** **Bike Shop (Varejo de Balcão) + Oficina Especializada (Ordens de Serviço)**.
- **Contexto Acadêmico:** Projeto prático da disciplina *Sistemas de Informação e Tecnologias* (UFAPE — 2026.2).
- **Etapas Avaliativas:**
  1. **1ª VA (Camada Operacional / ERP):** Cadastros, Compras, Estoque, Vendas, Operacional (Oficina/OS), Financeiro *(peso elevado: 20% da nota)* e Autenticação Google, com integração transacional real entre módulos.
  2. **2ª VA (Camada Gerencial / BI):** Dashboards, KPIs e análises temporais/comparativas conectados **exclusivamente** ao banco PostgreSQL alimentado pela 1ª VA *(é estritamente proibido usar dados externos, CSVs avulsos ou mocks fora do banco)*.
- **Fontes da Verdade em `docs/`:**
  - `docs/Estrutura do projeto SI 2026-2.pdf` — Requisitos oficiais e critérios de avaliação da disciplina.
  - `docs/regras_de_negocio.md` — Catálogo completo de regras (`RN-*`), fluxos e matriz de permissões. **Consulte sempre antes de implementar serviços.**
  - `docs/mer.md` — Modelo Entidade-Relacionamento (18 tabelas em 3FN, chaves `UUID`, FKs explícitas e restrições `CHECK`).

---

## 2. Stack Tecnológica e Restrições de Infraestrutura

A infraestrutura segue obrigatoriamente o padrão exigido pela disciplina:

- **Linguagem:** Python 3.11+ (ambiente virtual local em `.venv/`).
- **Arquitetura:** **Monólito Modular em Camadas** dentro da própria aplicação Python. **NÃO** introduza um servidor backend separado (ex.: FastAPI/Flask externo), pois o deploy oficial ocorre exclusivamente no **Streamlit Community Cloud** conectado ao **GitHub**.
- **Interface Web:** `streamlit >= 1.42` (navegação multipage via `st.navigation` e `st.Page`).
- **Banco de Dados:** **PostgreSQL** hospedado no **Supabase** (usar *Connection Pooler* com SSL e gerenciar engine com `st.cache_resource` para não esgotar conexões).
- **ORM e Persistência:** `SQLAlchemy 2.0` (`Mapped` / `mapped_column`) + driver `psycopg` (v3).
- **Validação e Contratos:** `Pydantic v2` + `decimal.Decimal`.
- **Autenticação:** Google OAuth 2.0 / OIDC nativo do Streamlit (`st.login`, `st.logout`, `st.user`) + `Authlib`.
- **Comprovantes em PDF:** `fpdf2` *(100% Python; evite libs que exijam binários de sistema no Linux como WeasyPrint/wkhtmltopdf)*.
- **BI e Visualização (2ª VA):** `pandas` + `plotly` + Views SQL (`vw_*`) no PostgreSQL.
- **Testes:** `pytest` (foco prioritário nas regras de negócio e integrações em `src/services/`).
- **Segredos:** Credenciais ficam exclusivamente em `.streamlit/secrets.toml` (local, ignorado pelo Git) e nos *Secrets* do Streamlit Community Cloud. Jamais faça hardcode de chaves ou URLs de banco com senha.

---

## 3. Estrutura de Diretórios e Responsabilidades por Camada

Respeite rigorosamente a separação de responsabilidades (Seção 5 do edital):

```text
ERP-horizonte-bikes/
├── .streamlit/          # config.toml e secrets.toml.example (secrets.toml nunca é versionado)
├── docs/                # Edital da disciplina, regras de negócio, MER e documentação técnica
├── sql/                 # Scripts DDL versionados, constraints, seeds e views analíticas (vw_*)
├── src/
│   ├── config/          # Engine/Session SQLAlchemy, leitura de secrets e setup de autenticação
│   ├── models/          # Modelos ORM SQLAlchemy 2.0 (tabelas, FKs, índices e constraints)
│   ├── schemas/         # DTOs e validações de entrada/saída com Pydantic v2
│   ├── repositories/    # Operações de leitura/escrita no banco (recebem a Session ativa)
│   ├── services/        # Regras de negócio (RN-*), RBAC e transações atômicas multi-módulo
│   ├── ui/
│   │   ├── components/  # Componentes visuais reutilizáveis do Streamlit
│   │   └── pages/       # Telas por módulo (Cadastro, Compras, Estoque, Vendas, Oficina, Financeiro, BI)
│   └── utils/           # Geração de comprovantes PDF (fpdf2), formatação PT-BR (R$, datas, CPF/CNPJ)
├── tests/               # Testes automatizados com Pytest
├── app.py               # Entrypoint: config da página, gate de login Google e roteamento por perfil
└── requirements.txt     # Dependências para deploy no Streamlit Community Cloud
```

### Regras de Ouro da Arquitetura
1. **`src/ui/` NÃO contém SQL nem regras de negócio:** as páginas apenas coletam inputs, exibem feedback e chamam funções de `src/services/`.
2. **`src/services/` NÃO importa `streamlit`:** mantenha a camada de serviços desacoplada da interface para permitir testes limpos com `pytest` e reuso futuro.
3. **Controle Transacional nos Serviços:** `repositories` executam operações na `Session` recebida (usando `session.flush()` quando precisarem de IDs), mas quem abre e confirma a transação atômica (`with session.begin():`) é sempre o `service`.

---

## 4. Invariantes Inegociáveis de Domínio e Dados

Qualquer código gerado ou alterado **deve** preservar estas regras:

1. **Proibição Absoluta de `DELETE` Físico, Validação Documental e Sobrescrita de Histórico (`RN-GER-01` / `RN-CAD-01` / `RN-CAD-02`):**
   - **Cadastros:** usam exclusão lógica (`ativo = FALSE`). Registros inativos não aparecem em novos lançamentos, mas permanecem íntegros para o histórico. CPF e CNPJ (em clientes e fornecedores) exigem **cálculo matemático real dos dígitos verificadores (módulo 11)** e máscara canônica.
   - **Transações (`compras`, `vendas`, `ordens_servico`, `movimentacoes_estoque`, `lancamentos_financeiros`):** jamais são deletadas ou sobrescritas destrutivamente. Cancelamentos usam status `CANCELADA`/`CANCELADO` + registros compensatórios de estorno no estoque (`ESTORNO_COMPRA`, `ESTORNO_VENDA`, `ESTORNO_OS`) e no financeiro (títulos `PENDENTE` passam a `CANCELADO`, enquanto parcelas já `PAGO` permanecem intactas e geram lançamento inverso de recomposição de caixa vinculado à mesma operação — atenção no BI para filtrar receita comercial por `origem IN ('VENDA', 'OS') AND tipo = 'RECEITA'`).
2. **Livro-Razão de Estoque, Saldo Não-Negativo e Insumos (`RN-EST-01` / `RN-EST-02` / `RN-EST-05` / `RN-CAD-04`):**
   - É proibido `estoque_atual < 0` (todas as quantidades são inteiras por unidade/embalagem). Toda saída deve validar disponibilidade dentro da transação.
   - Jamais atualize `produtos.estoque_atual` ou `custo_medio` pelo CRUD de cadastros ou sem gravar simultaneamente uma linha imutável em `movimentacoes_estoque` (`tipo`, `quantidade`, `saldo_anterior`, `saldo_posterior`, `custo_unitario`, `origem`, `usuario_id`, `criado_em`).
   - Produtos distinguem-se entre `REVENDA` (vendidos no balcão ou aplicados unitariamente em `os_pecas`, com `preco_venda > 0`) e `INSUMO_OFICINA` (graxas, óleos, desengraxantes controlados por embalagem fechada, bloqueados no PDV, baixados via requisição `CONSUMO_OFICINA` quando abertos na bancada e custeados na margem operacional do BI).
3. **Integrações Atômicas Obrigatórias entre Módulos (`RN-GER-02`):**
   - **Recebimento de Compra (`ABERTA → RECEBIDA`):** soma estoque (`ENTRADA_COMPRA`) + recalcula `custo_medio` ponderado do produto + gera `1..N` parcelas em Contas a Pagar (`DESPESA`, origem `COMPRA`).
   - **Conclusão de Venda (`CONCLUIDA`):** valida e baixa estoque (`SAIDA_VENDA`) + congela `custo_unitario_momento` no item vendido (para cálculo fiel de margem no BI) + gera `1..N` parcelas em Contas a Receber (`RECEITA`, origem `VENDA`) + habilita PDF.
   - **Fluxo da Oficina (OS):**
     - `ABERTA` / `AGUARDANDO_APROVACAO`: apenas orçamento (sem impacto em estoque ou financeiro).
     - Entrada em `EM_MANUTENCAO` (ou adição de peça durante manutenção): valida e baixa peças do estoque imediatamente (`SAIDA_OS`).
     - Avanço para `PRONTA`: exige ao menos 1 serviço de mão de obra vinculado.
     - Fechamento em `ENTREGUE`: gera `1..N` parcelas em Contas a Receber (`RECEITA`, origem `OS`, somando serviços + peças - desconto) + habilita PDF.
     - Toda mudança de status da OS grava log em `os_historico_status` com timestamp para cálculo de SLA na 2ª VA.
4. **Precisão Monetária (`RN-GER-03`):**
   - Use **sempre** `NUMERIC(12, 2)` no PostgreSQL e `decimal.Decimal` no Python para preços, custos, descontos e parcelas. **Nunca use `float`** em cálculos financeiros.
5. **Chaves `UUID` + Códigos Amigáveis (`RN-GER-04`):**
   - Todas as PKs e FKs do banco usam `UUID` (`UUID DEFAULT gen_random_uuid()` no PostgreSQL / `uuid.UUID` no SQLAlchemy e Pydantic).
   - Jamais exiba UUIDs crus na interface ou em PDFs: use os códigos únicos de negócio (`produtos.sku`, `servicos.codigo`, `compras.codigo` [`CP-...`], `vendas.codigo` [`VD-...`] e `ordens_servico.codigo` [`OS-...`]).
6. **Auditoria, Desempenho de Equipe e Temporalidade (`RN-AUTH-03` / `RN-VEN-06` / `RN-OFI-02`):**
   - Todas as transações registram `usuario_id` (`UUID`) e timestamps com fuso horário (`TIMESTAMPTZ`).
   - **Associação de Equipe para KPIs no BI (sem comissão financeira na 1ª VA):** `vendas.vendedor_id` assume o usuário logado por padrão, mas permite a `GERENTE`/`ADMIN` indicar o atendente responsável pela venda; `ordens_servico` mantém 1 único `mecanico_id` principal por OS (além de `aberto_por_id` e `entregue_por_id`), viabilizando métricas de conversão, desconto médio e tempo real vs. estimado no BI.

---

## 5. Controle de Acesso e Segregação de Funções (RBAC)

O sistema opera com 4 perfis (`RN-AUTH-02`):

- **`ADMIN` (Estratégico / Governança):** acesso total a todos os módulos + BI + **único perfil autorizado a gerenciar usuários e perfis**. *(Atenção: contas Google não pré-cadastradas em `usuarios` são bloqueadas no login; para avaliação do professor, pré-cadastre o e-mail Google/institucional dele na Gestão de Usuários ou via banco).*
- **`GERENTE` (Tático / Back-office):** Compras, Gestão de Estoque (produtos, preços, custos e ajustes manuais), Financeiro completo (Contas a Pagar/Receber, despesas avulsas `MANUAL`, Fluxo de Caixa), BI, estornos e descontos especiais (até 30%). Não gerencia usuários.
- **`ATENDENTE` (Operacional / Balcão):** Clientes e Bicicletas (CRUD e inativação), Vendas (desconto até 10%), abertura e entrega/faturamento (`ENTREGUE`) de OS, consulta de estoque/preço de venda *(sem ver preço de custo e sem ver Fornecedores)*. **Não acessa telas de Compras, Financeiro ou BI** (alimenta o Financeiro automaticamente nos bastidores ao faturar Venda/OS).
- **`MECANICO` (Operacional / Bancada):** Diagnóstico, inclusão de peças/serviços e execução técnica de OS até o status `PRONTA`, requisição de insumos fechados para a bancada (`CONSUMO_OFICINA`), consulta de Clientes, cadastro e edição técnica de Bicicletas *(sem inativar clientes ou bicicletas)* e consulta técnica de estoque *(sem ver custo)*. **Segregação de função:** mecânico nunca realiza a entrega financeira (`ENTREGUE`) nem acessa Vendas, Compras, Fornecedores, Financeiro ou BI.

---

## 6. Convenções de Código e Comandos Locais (Windows)

- **Idioma e Nomenclatura:** tabelas, colunas de domínio, serviços, textos de UI e documentação em **Português (PT-BR)** claro e padronizado (`snake_case` para banco/funções/variáveis, `PascalCase` para classes ORM/Pydantic). Use *type hints* em todas as funções das camadas `models`, `schemas`, `repositories` e `services`.
- **Execução no ambiente virtual local (`.venv` no PowerShell):**
  - Rodar aplicação: `.\.venv\Scripts\streamlit.exe run app.py`
  - Rodar testes: `.\.venv\Scripts\pytest.exe`
  - Instalar dependências: `.\.venv\Scripts\pip.exe install -r requirements.txt`
- **Manutenção documental:** sempre que uma regra de negócio for alterada ou refinada, atualize `docs/regras_de_negocio.md` e reflita o impacto aqui se afetar invariantes globais.

## 7. Interface, Design e Padrões de UX Escalável
- Para qualquer criação ou alteração de UI, siga obrigatoriamente as diretrizes da skill `anti-ai-design` (`.agents/skills/anti-ai-design/SKILL.md`).
- Sempre proponha a paleta e a estrutura visual antes de gerar o código da tela.
- **Listagens e Seleção de Registros (Padrão Obrigatório de Escalabilidade):**
  - **Proibido** carregar tabelas inteiras (`SELECT *` sem limite) em `st.selectbox` abaixo de tabelas para editar, inativar ou detalhar registros.
  - Todas as listagens de entidades e transações devem usar **paginação SQL real (`LIMIT / OFFSET` via `ResultadoPaginado` em `src/schemas/comum.py`)** combinada com **seleção direta de linha na própria tabela** (`render_tabela_selecionavel` e `render_controles_paginacao` em `src/ui/components/tabelas.py`, usando `on_select="rerun"` e `selection_mode="single-row"`), exibindo a barra de ações contextuais apenas para a linha clicada e formulários sob demanda em `st.dialog`.
  - Em modais e telas operacionais que precisem vincular outra entidade (ex.: Cliente na Bike/Venda/OS, Fornecedor na Compra, Produto/Serviço nos itens), utilize vínculo contextual pré-fixado ou **busca filtrada no banco com `LIMIT 20`** (`buscar_*_rapido`).