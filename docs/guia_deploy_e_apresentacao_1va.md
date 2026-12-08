# Guia Prático de Deploy (Supabase + Google OAuth + Streamlit Cloud) e Roteiro da 1ª VA

Este guia orienta passo a passo a publicação do **ERP Horizonte Bikes** em produção no **Streamlit Community Cloud** conectado ao **PostgreSQL (Supabase)** com **Autenticação Google OAuth 2.0**, além do roteiro de demonstração ao vivo para a avaliação da 1ª VA (Seção 9.5 do edital).

---

## Passo 1 — Configurar o PostgreSQL no Supabase e Popular os 6 Meses de Histórico

1. Acesse o painel do seu projeto no [Supabase](https://supabase.com/dashboard).
2. Clique em **Connect** (topo da página) → aba **Connection String** → selecione **Method: Transaction pooler** (porta **`6543`**).
3. Copie a URI (ela terá o formato abaixo) e substitua `[YOUR-PASSWORD]` pela senha real do banco:
   ```text
   postgresql://postgres.<PROJECT_REF>:<SUA_SENHA>@aws-0-sa-east-1.pooler.supabase.com:6543/postgres?sslmode=require
   ```
   > **Nota:** o ERP normaliza automaticamente `postgresql://` para `postgresql+psycopg://` e desativa *prepared statements* (`prepare_threshold=None`) para total compatibilidade com a porta `6543` (*Transaction Pooler*).
4. *(Opcional)* Se desejar inspecionar o DDL manualmente no **SQL Editor** do Supabase, os arquivos versionados estão em [001_schema.sql](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/sql/001_schema.sql) e [002_seed_base.sql](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/sql/002_seed_base.sql). O comando abaixo já garante as 18 tabelas, as contas `ADMIN` e executa a carga histórica de 6 meses pelos próprios `services`:

   **No Linux / macOS:**
   ```bash
   DATABASE_URL="postgresql://postgres.<PROJECT_REF>:<SUA_SENHA>@aws-0-sa-east-1.pooler.supabase.com:6543/postgres?sslmode=require" \
   .venv/bin/python scripts/popular_ambiente.py \
     --admin-email "seu-email@gmail.com" \
     --admin-nome "Seu Nome" \
     --professor-email "email-do-professor@ufape.edu.br" \
     --professor-nome "Prof. Assuero Fonseca Ximenes"
   ```

   **No Windows (PowerShell):**
   ```powershell
   $env:DATABASE_URL="postgresql://postgres.<PROJECT_REF>:<SUA_SENHA>@aws-0-sa-east-1.pooler.supabase.com:6543/postgres?sslmode=require"
   .\.venv\Scripts\python.exe scripts\popular_ambiente.py `
     --admin-email "seu-email@gmail.com" `
     --admin-nome "Seu Nome" `
     --professor-email "email-do-professor@ufape.edu.br" `
     --professor-nome "Prof. Assuero Fonseca Ximenes"
   ```

   - O script é **idempotente**: se você já tiver executado a carga e precisar apenas adicionar ou liberar o e-mail do professor mais tarde, pode executá-lo novamente sem duplicar dados (ou pré-cadastrar diretamente pela tela **Usuários e Perfis** estando logado como `ADMIN`).

---

## Passo 2 — Configurar Google OAuth 2.0 (Local e Produção)

1. Acesse o [Google Cloud Console](https://console.cloud.google.com/) → **APIs e serviços** → **Tela de permissão OAuth** (ou *Google Auth Platform*):
   - Tipo de usuário: **Externo**.
   - Se o app permanecer em status **Teste** (*Testing*), adicione em **Usuários de teste** o seu e-mail Google **e** o e-mail Google/institucional do professor avaliador. *(Ou clique em **Publicar aplicativo** para permitir login de qualquer conta Google previamente cadastrada na tabela `usuarios` do ERP).*
2. Vá em **Credenciais** → **Criar credenciais** → **ID do cliente OAuth** → **Aplicativo da Web**.
3. Em **URIs de redirecionamento autorizados**, cadastre **as duas URLs**:
   - Desenvolvimento local:
     ```text
     http://localhost:8501/oauth2callback
     ```
   - Produção no Streamlit Community Cloud *(substitua pelo subdomínio real do seu app)*:
     ```text
     https://SEU-APP-HORIZONTE-BIKES.streamlit.app/oauth2callback
     ```
4. Copie o **ID do cliente (`client_id`)** e a **Chave secreta do cliente (`client_secret`)**.
5. Gere uma chave aleatória forte para o `cookie_secret`:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

---

## Passo 3 — Publicar no Streamlit Community Cloud

1. Faça `git push` da branch `main` atualizada para o repositório no GitHub (certificando-se de que `.streamlit/secrets.toml` **não** está versionado — ele já é ignorado pelo `.gitignore`).
2. Acesse [share.streamlit.io](https://share.streamlit.io/) e clique em **Create app** → **Yup, I have an app** (Deploy a public app from GitHub).
3. Preencha os campos:
   - **Repository:** seu repositório `ERP-horizonte-bikes`
   - **Branch:** `main`
   - **Main file path:** `app.py`
   - **App URL (custom subdomain):** escolha um nome limpo (ex.: `horizonte-bikes-erp`) e garanta que ele coincida exatamente com a URI `https://<subdominio>.streamlit.app/oauth2callback` cadastrada no Passo 2.
4. Clique em **Advanced settings...**:
   - **Python version:** selecione **`3.12`** (ou `3.11`).
   - **Secrets:** cole o bloco TOML abaixo preenchido com suas credenciais reais:

   ```toml
   [database]
   url = "postgresql+psycopg://postgres.<PROJECT_REF>:<SUA_SENHA>@aws-0-sa-east-1.pooler.supabase.com:6543/postgres?sslmode=require"

   [auth]
   redirect_uri = "https://SEU-APP-HORIZONTE-BIKES.streamlit.app/oauth2callback"
   cookie_secret = "COLE-AQUI-A-CHAVE-GERADA-NO-PASSO-2"
   client_id = "SEU-CLIENT-ID.apps.googleusercontent.com"
   client_secret = "SEU-CLIENT-SECRET"
   server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
   ```
5. Clique em **Deploy** e aguarde a instalação automática das dependências de [requirements.txt](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/requirements.txt).

---

## Passo 4 — Manter o Supabase Ativo Automaticamente (Keep-Alive)

O plano gratuito do Supabase pausa projetos após **7 dias sem atividade no banco**. Para evitar que o banco pause antes da avaliação do professor, o repositório já inclui o workflow [keepalive_supabase.yml](file:///home/joseportela/dev/ufape/ERP-horizonte-bikes/.github/workflows/keepalive_supabase.yml), que executa uma consulta somente leitura (`SELECT NOW(), COUNT(*) FROM usuarios`) a cada **3 dias**:

1. No seu repositório no GitHub, acesse **Settings → Secrets and variables → Actions → New repository secret**.
2. Preencha:
   - **Name:** `SUPABASE_DATABASE_URL`
   - **Secret:** a mesma URL do Transaction Pooler (porta `6543`, em uma única linha, com ou sem `+psycopg`).
3. Clique em **Add secret**.
4. Vá na aba **Actions → Keep-Alive Supabase (PostgreSQL) → Run workflow** para testar na hora e confirmar o ícone verde.

---

## Passo 5 — Checklist Pós-Deploy (Validação Obrigatória)

- [ ] **Bloqueio de conta não autorizada (`RN-AUTH-01`):** testar acesso com uma conta Google não cadastrada em `usuarios` e confirmar a exibição da tela **"Acesso não autorizado"** com botão *"Sair e usar outra conta"*.
- [ ] **Login do `ADMIN` e do Professor:** acessar com a conta Google vinculada, confirmar redirecionamento automático para **Visão Geral** e conferir na aba **Usuários e Perfis** que `ultimo_login_em` foi atualizado.
- [ ] **Segregação RBAC ao vivo:** usar o seletor **"Visualizar como perfil"** na barra lateral (`ADMIN → GERENTE → ATENDENTE → MECANICO`) confirmando ocultação de custos/fornecedores/compras/financeiro conforme o perfil.
- [ ] **Emissão de PDF na nuvem:** baixar um comprovante de Venda (`VD-...pdf`) e um comprovante de OS (`OS-...pdf`) diretamente pela URL pública.

---

## Passo 6 — Roteiro de Apresentação Ao Vivo (5 Minutos — Seção 9.5)

A carga histórica deixa operações prontas em todos os módulos para uma demonstração fluida de ponta a ponta:

1. **Autenticação e Governança (30s):** abrir a URL pública no Streamlit Cloud, realizar login com Google e mostrar na barra lateral o card do colaborador e o seletor de perfis RBAC + tela **Usuários e Perfis**.
2. **Cadastros Mestres e Estoque Crítico (45s):** abrir **Cadastros** (mostrar Clientes + Frota de Bicicletas e separação `REVENDA` vs. `INSUMO_OFICINA`), depois abrir **Estoque** destacando os alertas de *Ponto de Reposição* / *Sem Saldo* e o **Livro-Razão imutável**.
3. **Integração Compra → Estoque → Contas a Pagar (1 min):** abrir **Compras**, selecionar um dos pedidos `ABERTA`, clicar em **Confirmar recebimento**, mostrar a prévia de recálculo do **custo médio ponderado** e das parcelas, confirmar e evidenciar o saldo atualizado no Estoque.
4. **Integração Venda → Estoque → Contas a Receber + PDF (1 min):** abrir **Vendas**, selecionar um dos orçamentos em aberto, clicar em **Concluir / Faturar** (à vista ou parcelado) e baixar imediatamente o **Comprovante PDF (`VD-....pdf`)**.
5. **Oficina Especializada, Segregação de Funções e SLA (1 min):** abrir **Oficina (OS)**, mostrar a fila com OS em `ABERTA`, `AGUARDANDO_APROVACAO`, `EM_MANUTENCAO` e `PRONTA`; alternar o perfil para `MECANICO` (mostrando que ele opera a bancada mas não fatura `ENTREGUE`), voltar para `ATENDENTE`/`ADMIN`, clicar na OS `PRONTA` em **Registrar entrega e faturar**, baixar o **PDF (`OS-....pdf`)** e abrir **Detalhar OS e SLA** para exibir a linha do tempo de timestamps.
6. **Consolidação Financeira e Fluxo de Caixa (1 min):** abrir **Financeiro**, mostrar os títulos recém-gerados em **Contas a Receber** e **Contas a Pagar**, destacar os títulos vencidos (`RN-FIN-04`), liquidar um título pendente (`RN-FIN-03`) e exibir na aba **Fluxo de Caixa (Realizado vs. Projetado)** a conciliação dos 6 meses pelas 4 origens (`VENDA`, `OS`, `COMPRA`, `MANUAL`) e o gráfico comparativo pronto para a **2ª VA**.
