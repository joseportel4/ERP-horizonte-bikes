-- =============================================================================
-- ERP Horizonte Bikes — Schema Relacional Completo (PostgreSQL 15+ / Supabase)
-- Baseado em docs/mer.md e docs/regras_de_negocio.md
-- =============================================================================

BEGIN;

-- Função utilitária para atualizar automaticamente a coluna atualizado_em
CREATE OR REPLACE FUNCTION fn_atualizar_timestamp()
RETURNS TRIGGER AS $$
BEGIN
    NEW.atualizado_em = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- =============================================================================
-- 1. AUTENTICAÇÃO E CONTROLE DE ACESSO
-- =============================================================================

CREATE TABLE IF NOT EXISTS usuarios (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nome VARCHAR(120) NOT NULL,
    email VARCHAR(180) NOT NULL UNIQUE,
    google_sub VARCHAR(120) UNIQUE,
    avatar_url TEXT,
    perfil VARCHAR(20) NOT NULL,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    ultimo_login_em TIMESTAMPTZ,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_usuarios_perfil CHECK (
        perfil IN ('ADMIN', 'GERENTE', 'ATENDENTE', 'MECANICO')
    )
);

-- =============================================================================
-- 2. CADASTROS MESTRES
-- =============================================================================

CREATE TABLE IF NOT EXISTS clientes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nome VARCHAR(150) NOT NULL,
    cpf_cnpj VARCHAR(18) UNIQUE,
    telefone VARCHAR(25),
    email VARCHAR(180),
    endereco TEXT,
    observacoes TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_por_id UUID REFERENCES usuarios(id) ON DELETE RESTRICT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bicicletas_clientes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    cliente_id UUID NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,
    marca VARCHAR(80) NOT NULL,
    modelo VARCHAR(100) NOT NULL,
    aro VARCHAR(20),
    cor VARCHAR(50),
    numero_serie VARCHAR(80),
    observacoes TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS fornecedores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    razao_social VARCHAR(160) NOT NULL,
    nome_fantasia VARCHAR(160),
    cnpj_cpf VARCHAR(18) NOT NULL UNIQUE,
    contato_nome VARCHAR(100),
    telefone VARCHAR(25),
    email VARCHAR(180),
    observacoes TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS categorias_produto (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nome VARCHAR(80) NOT NULL UNIQUE,
    descricao TEXT,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS produtos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    categoria_id UUID NOT NULL REFERENCES categorias_produto(id) ON DELETE RESTRICT,
    sku VARCHAR(50) NOT NULL UNIQUE,
    nome VARCHAR(160) NOT NULL,
    descricao TEXT,
    tipo_item VARCHAR(20) NOT NULL,
    unidade VARCHAR(20) NOT NULL DEFAULT 'UN',
    custo_medio NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    preco_venda NUMERIC(12, 2),
    estoque_atual INTEGER NOT NULL DEFAULT 0,
    estoque_minimo INTEGER NOT NULL DEFAULT 0,
    localizacao VARCHAR(80),
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_produtos_tipo_item CHECK (
        tipo_item IN ('REVENDA', 'INSUMO_OFICINA')
    ),
    CONSTRAINT ck_produtos_saldos_positivos CHECK (
        custo_medio >= 0 AND estoque_atual >= 0 AND estoque_minimo >= 0
    ),
    CONSTRAINT ck_produtos_preco_por_tipo CHECK (
        (tipo_item = 'REVENDA' AND preco_venda IS NOT NULL AND preco_venda > 0)
        OR (tipo_item = 'INSUMO_OFICINA' AND preco_venda IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS servicos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    codigo VARCHAR(30) NOT NULL UNIQUE,
    nome VARCHAR(140) NOT NULL,
    descricao TEXT,
    preco_base NUMERIC(12, 2) NOT NULL,
    tempo_estimado_min INTEGER,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_servicos_valores CHECK (
        preco_base > 0 AND (tempo_estimado_min IS NULL OR tempo_estimado_min > 0)
    )
);

-- =============================================================================
-- 3. COMPRAS
-- =============================================================================

CREATE TABLE IF NOT EXISTS compras (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    codigo VARCHAR(30) NOT NULL UNIQUE,
    fornecedor_id UUID NOT NULL REFERENCES fornecedores(id) ON DELETE RESTRICT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    recebido_por_id UUID REFERENCES usuarios(id) ON DELETE RESTRICT,
    numero_nota VARCHAR(60),
    status VARCHAR(20) NOT NULL DEFAULT 'ABERTA',
    valor_total NUMERIC(12, 2) NOT NULL,
    data_emissao DATE NOT NULL DEFAULT CURRENT_DATE,
    recebida_em TIMESTAMPTZ,
    cancelada_em TIMESTAMPTZ,
    motivo_cancelamento TEXT,
    observacoes TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_compras_status CHECK (
        status IN ('ABERTA', 'RECEBIDA', 'CANCELADA')
    ),
    CONSTRAINT ck_compras_valor_positivo CHECK (valor_total > 0)
);

CREATE TABLE IF NOT EXISTS itens_compra (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    compra_id UUID NOT NULL REFERENCES compras(id) ON DELETE RESTRICT,
    produto_id UUID NOT NULL REFERENCES produtos(id) ON DELETE RESTRICT,
    quantidade INTEGER NOT NULL,
    custo_unitario NUMERIC(12, 2) NOT NULL,
    subtotal NUMERIC(12, 2) NOT NULL,
    CONSTRAINT ck_itens_compra_valores CHECK (
        quantidade > 0 AND custo_unitario > 0 AND subtotal > 0
    )
);

-- =============================================================================
-- 4. VENDAS (VAREJO / BALCÃO)
-- =============================================================================

CREATE TABLE IF NOT EXISTS vendas (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    codigo VARCHAR(30) NOT NULL UNIQUE,
    cliente_id UUID REFERENCES clientes(id) ON DELETE RESTRICT,
    vendedor_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    status VARCHAR(20) NOT NULL DEFAULT 'ORCAMENTO',
    subtotal NUMERIC(12, 2) NOT NULL,
    desconto NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    valor_total NUMERIC(12, 2) NOT NULL,
    forma_pagamento VARCHAR(25),
    numero_parcelas INTEGER NOT NULL DEFAULT 1,
    concluida_em TIMESTAMPTZ,
    cancelada_em TIMESTAMPTZ,
    motivo_cancelamento TEXT,
    observacoes TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_vendas_status CHECK (
        status IN ('ORCAMENTO', 'CONCLUIDA', 'CANCELADA')
    ),
    CONSTRAINT ck_vendas_valores CHECK (
        subtotal > 0 AND desconto >= 0 AND valor_total > 0 AND numero_parcelas >= 1
    ),
    CONSTRAINT ck_vendas_forma_pagamento CHECK (
        forma_pagamento IS NULL OR forma_pagamento IN (
            'DINHEIRO', 'PIX', 'CARTAO_DEBITO', 'CARTAO_CREDITO', 'BOLETO', 'CREDIARIO'
        )
    ),
    CONSTRAINT ck_vendas_conclusao_cliente CHECK (
        status <> 'CONCLUIDA'
        OR (
            forma_pagamento IS NOT NULL
            AND (
                (forma_pagamento IN ('DINHEIRO', 'PIX', 'CARTAO_DEBITO') AND numero_parcelas = 1)
                OR cliente_id IS NOT NULL
            )
        )
    )
);

CREATE TABLE IF NOT EXISTS itens_venda (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    venda_id UUID NOT NULL REFERENCES vendas(id) ON DELETE RESTRICT,
    produto_id UUID NOT NULL REFERENCES produtos(id) ON DELETE RESTRICT,
    quantidade INTEGER NOT NULL,
    preco_unitario NUMERIC(12, 2) NOT NULL,
    custo_unitario_momento NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    subtotal NUMERIC(12, 2) NOT NULL,
    CONSTRAINT ck_itens_venda_valores CHECK (
        quantidade > 0 AND preco_unitario > 0 AND custo_unitario_momento >= 0 AND subtotal > 0
    )
);

-- =============================================================================
-- 5. OPERACIONAL — OFICINA (ORDENS DE SERVIÇO)
-- =============================================================================

CREATE TABLE IF NOT EXISTS ordens_servico (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    codigo VARCHAR(30) NOT NULL UNIQUE,
    cliente_id UUID NOT NULL REFERENCES clientes(id) ON DELETE RESTRICT,
    bicicleta_id UUID NOT NULL REFERENCES bicicletas_clientes(id) ON DELETE RESTRICT,
    mecanico_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    aberto_por_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    entregue_por_id UUID REFERENCES usuarios(id) ON DELETE RESTRICT,
    status VARCHAR(30) NOT NULL DEFAULT 'ABERTA',
    problema_relatado TEXT NOT NULL,
    diagnostico_tecnico TEXT,
    observacoes TEXT,
    valor_servicos NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    valor_pecas NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    desconto NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    valor_total NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    forma_pagamento VARCHAR(25),
    numero_parcelas INTEGER NOT NULL DEFAULT 1,
    previsao_entrega TIMESTAMPTZ,
    aprovada_em TIMESTAMPTZ,
    iniciada_manutencao_em TIMESTAMPTZ,
    pronta_em TIMESTAMPTZ,
    entregue_em TIMESTAMPTZ,
    cancelada_em TIMESTAMPTZ,
    motivo_cancelamento TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_os_status CHECK (
        status IN (
            'ABERTA', 'AGUARDANDO_APROVACAO', 'EM_MANUTENCAO',
            'PRONTA', 'ENTREGUE', 'CANCELADA'
        )
    ),
    CONSTRAINT ck_os_valores CHECK (
        valor_servicos >= 0 AND valor_pecas >= 0 AND desconto >= 0
        AND valor_total >= 0 AND numero_parcelas >= 1
    ),
    CONSTRAINT ck_os_forma_pagamento CHECK (
        forma_pagamento IS NULL OR forma_pagamento IN (
            'DINHEIRO', 'PIX', 'CARTAO_DEBITO', 'CARTAO_CREDITO', 'BOLETO', 'CREDIARIO'
        )
    ),
    CONSTRAINT ck_os_entrega_faturada CHECK (
        status <> 'ENTREGUE'
        OR (valor_total > 0 AND forma_pagamento IS NOT NULL AND entregue_por_id IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS os_servicos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ordem_servico_id UUID NOT NULL REFERENCES ordens_servico(id) ON DELETE RESTRICT,
    servico_id UUID NOT NULL REFERENCES servicos(id) ON DELETE RESTRICT,
    quantidade INTEGER NOT NULL DEFAULT 1,
    preco_unitario NUMERIC(12, 2) NOT NULL,
    subtotal NUMERIC(12, 2) NOT NULL,
    observacao VARCHAR(255),
    CONSTRAINT ck_os_servicos_valores CHECK (
        quantidade > 0 AND preco_unitario > 0 AND subtotal > 0
    )
);

CREATE TABLE IF NOT EXISTS os_pecas (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ordem_servico_id UUID NOT NULL REFERENCES ordens_servico(id) ON DELETE RESTRICT,
    produto_id UUID NOT NULL REFERENCES produtos(id) ON DELETE RESTRICT,
    quantidade INTEGER NOT NULL,
    preco_unitario NUMERIC(12, 2) NOT NULL,
    custo_unitario_momento NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    subtotal NUMERIC(12, 2) NOT NULL,
    estoque_baixado BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT ck_os_pecas_valores CHECK (
        quantidade > 0 AND preco_unitario > 0 AND custo_unitario_momento >= 0 AND subtotal > 0
    )
);

CREATE TABLE IF NOT EXISTS os_historico_status (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ordem_servico_id UUID NOT NULL REFERENCES ordens_servico(id) ON DELETE RESTRICT,
    status_anterior VARCHAR(30),
    status_novo VARCHAR(30) NOT NULL,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    observacao TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_os_hist_status_novo CHECK (
        status_novo IN (
            'ABERTA', 'AGUARDANDO_APROVACAO', 'EM_MANUTENCAO',
            'PRONTA', 'ENTREGUE', 'CANCELADA'
        )
    )
);

-- =============================================================================
-- 6. ESTOQUE — LIVRO RAZÃO IMUTÁVEL (LEDGER)
-- =============================================================================

CREATE TABLE IF NOT EXISTS movimentacoes_estoque (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    produto_id UUID NOT NULL REFERENCES produtos(id) ON DELETE RESTRICT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    tipo VARCHAR(30) NOT NULL,
    quantidade INTEGER NOT NULL,
    saldo_anterior INTEGER NOT NULL,
    saldo_posterior INTEGER NOT NULL,
    custo_unitario NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    compra_id UUID REFERENCES compras(id) ON DELETE RESTRICT,
    venda_id UUID REFERENCES vendas(id) ON DELETE RESTRICT,
    ordem_servico_id UUID REFERENCES ordens_servico(id) ON DELETE RESTRICT,
    motivo TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_mov_estoque_tipo CHECK (
        tipo IN (
            'ENTRADA_COMPRA', 'SAIDA_VENDA', 'SAIDA_OS', 'CONSUMO_OFICINA',
            'ESTORNO_COMPRA', 'ESTORNO_VENDA', 'ESTORNO_OS',
            'AJUSTE_ENTRADA', 'AJUSTE_SAIDA'
        )
    ),
    CONSTRAINT ck_mov_estoque_valores CHECK (
        quantidade > 0 AND saldo_anterior >= 0 AND saldo_posterior >= 0 AND custo_unitario >= 0
    ),
    CONSTRAINT ck_mov_estoque_origem_exclusiva CHECK (
        (tipo IN ('ENTRADA_COMPRA', 'ESTORNO_COMPRA')
            AND compra_id IS NOT NULL AND venda_id IS NULL AND ordem_servico_id IS NULL)
        OR (tipo IN ('SAIDA_VENDA', 'ESTORNO_VENDA')
            AND venda_id IS NOT NULL AND compra_id IS NULL AND ordem_servico_id IS NULL)
        OR (tipo IN ('SAIDA_OS', 'ESTORNO_OS')
            AND ordem_servico_id IS NOT NULL AND compra_id IS NULL AND venda_id IS NULL)
        OR (tipo IN ('CONSUMO_OFICINA', 'AJUSTE_ENTRADA', 'AJUSTE_SAIDA')
            AND compra_id IS NULL AND venda_id IS NULL AND ordem_servico_id IS NULL
            AND motivo IS NOT NULL)
    )
);

-- =============================================================================
-- 7. FINANCEIRO (CONTAS A PAGAR, CONTAS A RECEBER E FLUXO DE CAIXA)
-- =============================================================================

CREATE TABLE IF NOT EXISTS categorias_financeiras (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nome VARCHAR(100) NOT NULL UNIQUE,
    tipo VARCHAR(15) NOT NULL,
    ativo BOOLEAN NOT NULL DEFAULT TRUE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_cat_financeiras_tipo CHECK (tipo IN ('RECEITA', 'DESPESA'))
);

CREATE TABLE IF NOT EXISTS lancamentos_financeiros (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    categoria_financeira_id UUID NOT NULL REFERENCES categorias_financeiras(id) ON DELETE RESTRICT,
    tipo VARCHAR(15) NOT NULL,
    origem VARCHAR(15) NOT NULL,
    descricao VARCHAR(200) NOT NULL,
    numero_parcela INTEGER NOT NULL DEFAULT 1,
    total_parcelas INTEGER NOT NULL DEFAULT 1,
    valor_original NUMERIC(12, 2) NOT NULL,
    valor_pago NUMERIC(12, 2),
    data_competencia DATE NOT NULL,
    data_vencimento DATE NOT NULL,
    data_pagamento DATE,
    forma_pagamento VARCHAR(25),
    status VARCHAR(15) NOT NULL DEFAULT 'PENDENTE',
    compra_id UUID REFERENCES compras(id) ON DELETE RESTRICT,
    venda_id UUID REFERENCES vendas(id) ON DELETE RESTRICT,
    ordem_servico_id UUID REFERENCES ordens_servico(id) ON DELETE RESTRICT,
    usuario_id UUID NOT NULL REFERENCES usuarios(id) ON DELETE RESTRICT,
    baixado_por_id UUID REFERENCES usuarios(id) ON DELETE RESTRICT,
    observacoes TEXT,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_lanc_fin_tipo CHECK (tipo IN ('RECEITA', 'DESPESA')),
    CONSTRAINT ck_lanc_fin_origem CHECK (origem IN ('COMPRA', 'VENDA', 'OS', 'MANUAL')),
    CONSTRAINT ck_lanc_fin_status CHECK (status IN ('PENDENTE', 'PAGO', 'CANCELADO')),
    CONSTRAINT ck_lanc_fin_parcelas CHECK (
        numero_parcela >= 1 AND total_parcelas >= 1 AND numero_parcela <= total_parcelas
    ),
    CONSTRAINT ck_lanc_fin_valores CHECK (
        valor_original > 0 AND (valor_pago IS NULL OR valor_pago > 0)
    ),
    CONSTRAINT ck_lanc_fin_liquidacao CHECK (
        status <> 'PAGO'
        OR (valor_pago IS NOT NULL AND data_pagamento IS NOT NULL AND forma_pagamento IS NOT NULL)
    ),
    CONSTRAINT ck_lanc_fin_origem_exclusiva CHECK (
        (origem = 'COMPRA' AND compra_id IS NOT NULL AND venda_id IS NULL AND ordem_servico_id IS NULL)
        OR (origem = 'VENDA' AND venda_id IS NOT NULL AND compra_id IS NULL AND ordem_servico_id IS NULL)
        OR (origem = 'OS' AND ordem_servico_id IS NOT NULL AND compra_id IS NULL AND venda_id IS NULL)
        OR (origem = 'MANUAL' AND compra_id IS NULL AND venda_id IS NULL AND ordem_servico_id IS NULL)
    )
);

-- =============================================================================
-- 8. TRIGGERS DE ATUALIZAÇÃO DE TIMESTAMP (atualizado_em)
-- =============================================================================

DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'usuarios', 'clientes', 'bicicletas_clientes', 'fornecedores',
        'categorias_produto', 'produtos', 'servicos', 'compras',
        'vendas', 'ordens_servico', 'categorias_financeiras', 'lancamentos_financeiros'
    ]
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS trg_%I_atualizado_em ON %I;', tbl, tbl);
        EXECUTE format(
            'CREATE TRIGGER trg_%I_atualizado_em BEFORE UPDATE ON %I '
            'FOR EACH ROW EXECUTE FUNCTION fn_atualizar_timestamp();',
            tbl, tbl
        );
    END LOOP;
END;
$$;

-- =============================================================================
-- 9. ÍNDICES DE PERFORMANCE E SUPORTE ANALÍTICO 
-- =============================================================================

CREATE INDEX IF NOT EXISTS idx_bicicletas_cliente ON bicicletas_clientes(cliente_id);
CREATE INDEX IF NOT EXISTS idx_produtos_categoria ON produtos(categoria_id);
CREATE INDEX IF NOT EXISTS idx_produtos_tipo_ativo ON produtos(tipo_item, ativo);
CREATE INDEX IF NOT EXISTS idx_compras_fornecedor_status ON compras(fornecedor_id, status);
CREATE INDEX IF NOT EXISTS idx_itens_compra_compra ON itens_compra(compra_id);
CREATE INDEX IF NOT EXISTS idx_vendas_status_concluida ON vendas(status, concluida_em);
CREATE INDEX IF NOT EXISTS idx_vendas_cliente ON vendas(cliente_id);
CREATE INDEX IF NOT EXISTS idx_itens_venda_venda ON itens_venda(venda_id);
CREATE INDEX IF NOT EXISTS idx_os_status_criado ON ordens_servico(status, criado_em);
CREATE INDEX IF NOT EXISTS idx_os_cliente_bike ON ordens_servico(cliente_id, bicicleta_id);
CREATE INDEX IF NOT EXISTS idx_os_mecanico ON ordens_servico(mecanico_id);
CREATE INDEX IF NOT EXISTS idx_os_servicos_os ON os_servicos(ordem_servico_id);
CREATE INDEX IF NOT EXISTS idx_os_pecas_os ON os_pecas(ordem_servico_id);
CREATE INDEX IF NOT EXISTS idx_os_hist_os_criado ON os_historico_status(ordem_servico_id, criado_em);
CREATE INDEX IF NOT EXISTS idx_mov_estoque_prod_criado ON movimentacoes_estoque(produto_id, criado_em);
CREATE INDEX IF NOT EXISTS idx_mov_estoque_tipo_criado ON movimentacoes_estoque(tipo, criado_em);
CREATE INDEX IF NOT EXISTS idx_lanc_fin_status_venc ON lancamentos_financeiros(status, data_vencimento);
CREATE INDEX IF NOT EXISTS idx_lanc_fin_tipo_pagto ON lancamentos_financeiros(tipo, data_pagamento);
CREATE INDEX IF NOT EXISTS idx_lanc_fin_origem ON lancamentos_financeiros(origem);

COMMIT;
