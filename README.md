# Horizonte Bikes — ERP & BI

Sistema Integrado de Gestão (**ERP Transacional + Business Intelligence**) desenvolvido para o domínio **Bike Shop (Varejo de Balcão) + Oficina Especializada (Ordens de Serviço)**, no contexto da disciplina *Sistemas de Informação e Tecnologias* (UFAPE — 2026.2).

---

## Stack Tecnológica

- **Linguagem:** Python 3.11+
- **Interface Web:** Streamlit (`st.navigation`, `st.Page`, `@st.dialog`)
- **Banco de Dados:** PostgreSQL 15+ (hospedado no **Supabase**, Transaction Pooler `:6543`)
- **ORM & Validação:** SQLAlchemy 2.0 + `psycopg` v3 + Pydantic v2 (`decimal.Decimal`)
- **Autenticação & RBAC:** Google OAuth 2.0 / OIDC nativo (`st.login`, `st.logout`, `st.user` + `Authlib`) com 4 perfis (`ADMIN`, `GERENTE`, `ATENDENTE`, `MECANICO`)
- **Comprovantes em PDF:** `fpdf2` (100% Python)
- **Visualização & BI:** Pandas + Plotly
- **Testes Automatizados:** Pytest + `streamlit.testing.v1.AppTest`

---

## Módulos Entregues (1ª VA)

1. **Autenticação Google & Governança de Usuários (`ADMIN`):** login obrigatório com vínculo prévio, segregação de funções (RBAC) e modo de simulação de perfis.
2. **Cadastros Mestres:** Clientes, Frota de Bicicletas, Fornecedores, Categorias, Produtos (`REVENDA`), Insumos de Oficina (`INSUMO_OFICINA`) e Serviços de Mão de Obra, com validação Módulo 11 de CPF/CNPJ e exclusão lógica (`ativo = FALSE`).
3. **Compras e Recebimento:** pedidos de reposição, recebimento atômico (entrada no estoque + recálculo de custo médio ponderado + Contas a Pagar parcelado) e estorno sincronizado.
4. **Estoque e Livro-Razão:** saldos disponíveis, alertas de ponto de reposição e saldo zerado, livro-razão imutável, ajustes manuais auditados e requisição interna de insumos fechados para bancada (`CONSUMO_OFICINA`).
5. **Vendas de Balcão (PDV):** orçamentos, faturamento à vista ou parcelado, alçadas de desconto (`10%` Balcão / `30%` Gestão), congelamento de custo unitário, estorno integrado e comprovante PDF (`VD-AAAA-NNNN.pdf`).
6. **Oficina Especializada (Ordens de Serviço):** máquina de estados completa (`ABERTA → AGUARDANDO_APROVACAO → EM_MANUTENCAO → PRONTA → ENTREGUE | CANCELADA`), baixa imediata de peças na manutenção, trilha de SLA (`os_historico_status`), segregação entre bancada e caixa e comprovante PDF (`OS-AAAA-NNNN.pdf`).
7. **Financeiro Completo:** Contas a Receber, Contas a Pagar, despesas/receitas avulsas (`MANUAL`), Plano de Contas, detecção dinâmica de inadimplência/atraso, liquidação preservando valor original e **Fluxo de Caixa (Realizado vs. Projetado)** conciliado pelas 4 origens.

---

## Estrutura do Projeto

```text
ERP-horizonte-bikes/
├── .streamlit/              # Configuração visual (config.toml) e template secrets.toml.example
├── docs/                    # Documentação técnica da 1ª VA, MER, regras de negócio e guia de deploy
├── scripts/                 # CLI idempotente de bootstrap e carga histórica de 6 meses via services
├── sql/                     # DDL versionado (001_schema.sql) e seeds base (002_seed_base.sql)
├── src/
│   ├── config/              # Engine SQLAlchemy (st.cache_resource), sessão e OAuth
│   ├── models/              # 18 entidades ORM SQLAlchemy 2.0 (UUID, FKs, CHECKs, índices)
│   ├── schemas/             # Contratos DTO e validações Pydantic v2
│   ├── repositories/        # Consultas SQL paginadas (LIMIT/OFFSET) e persistência
│   ├── services/            # Regras de negócio (RN-*), RBAC, transações ACID e seed histórico
│   ├── ui/                  # Tema visual 60-30-10, componentes reutilizáveis e páginas por módulo
│   └── utils/               # Geradores de comprovante PDF (fpdf2) e formatadores PT-BR
├── tests/                   # Suíte automatizada Pytest (domínio, banco, PDF, RBAC, UI e seed)
├── app.py                   # Entrypoint da aplicação Streamlit
└── requirements.txt         # Dependências para execução local e Streamlit Community Cloud
```

---

## Execução Local

### 1. Criar ambiente virtual e instalar dependências

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configurar credenciais locais
Copie `.streamlit/secrets.toml.example` para `.streamlit/secrets.toml` e preencha `[database].url` (Supabase Pooler porta `6543`) e `[auth]` (Google OAuth 2.0).

### 3. Preparar banco e popular 6 meses de histórico realista (idempotente)
```bash
python scripts/popular_ambiente.py \
  --admin-email "seu-email@gmail.com" \
  --professor-email "professor@ufape.edu.br"
```

### 4. Executar a aplicação e os testes automatizados
```bash
streamlit run app.py
pytest -v
```

---

## Documentação do Projeto

- [Documento Técnico Oficial da 1ª VA](docs/documento_tecnico_1va.md) *(Seções 9.4.2 e 9.5 do edital)*
- [Guia Prático de Deploy (Supabase + Streamlit Cloud) e Roteiro da 1ª VA](docs/guia_deploy_e_apresentacao_1va.md)
- [Catálogo de Regras de Negócio (`RN-*`) e Matriz RBAC](docs/regras_de_negocio.md)
- [Modelo Entidade-Relacionamento (MER — 18 Tabelas em 3FN)](docs/mer.md)
- [Plano de Desenvolvimento Incremental (Fases 0 a 8)](docs/plano_desenvolvimento.md)
