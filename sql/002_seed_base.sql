-- =============================================================================
-- ERP Horizonte Bikes — Seeds Base de Domínio (Idempotente)
-- Categorias de Produtos, Plano de Contas Financeiro e Catálogo Base de Serviços
-- =============================================================================

BEGIN;

-- 1. Categorias de Produto (Loja + Oficina)
INSERT INTO categorias_produto (nome, descricao) VALUES
    ('Bicicletas', 'Bicicletas completas urbanas, MTB, speed e infantis'),
    ('Pneus e Câmaras', 'Pneus, câmaras de ar, fitas antifuro e válvulas tubeless'),
    ('Transmissão', 'Correntes, cassetes, pedivelas, câmbios dianteiros e traseiros'),
    ('Freios', 'Pastilhas, sapatas, discos/rotores, cabos e conduítes'),
    ('Suspensão e Direção', 'Garfos, suspensões, caixas de direção e guidões'),
    ('Componentes', 'Selins, canotes, pedais, rodas, cubos e movimentos centrais'),
    ('Acessórios', 'Capacetes, iluminação, caramanholas, suportes, cadeados e bombas'),
    ('Insumos de Oficina', 'Graxas, óleos minerais/DOT, desengraxantes e fluidos de bancada')
ON CONFLICT (nome) DO NOTHING;

-- 2. Categorias Financeiras (Plano de Contas Simplificado)
INSERT INTO categorias_financeiras (nome, tipo) VALUES
    ('Receita de Vendas (Balcão)', 'RECEITA'),
    ('Receita de Oficina (Ordens de Serviço)', 'RECEITA'),
    ('Outras Receitas Operacionais', 'RECEITA'),
    ('Compra de Mercadorias e Insumos', 'DESPESA'),
    ('Aluguel e Condomínio', 'DESPESA'),
    ('Energia, Água e Internet', 'DESPESA'),
    ('Ferramentas e Manutenção da Oficina', 'DESPESA'),
    ('Pessoal e Pró-labore', 'DESPESA'),
    ('Impostos e Taxas', 'DESPESA'),
    ('Outras Despesas Administrativas', 'DESPESA')
ON CONFLICT (nome) DO NOTHING;

-- 3. Catálogo Base de Serviços da Oficina (Mão de Obra + Insumos Embutidos)
INSERT INTO servicos (codigo, nome, descricao, preco_base, tempo_estimado_min) VALUES
    ('SRV-REV-001', 'Revisão Simples / Lavagem Técnica', 'Lavagem detalhada, desengraxe da relação, lubrificação e regulagem básica de marchas e freios.', 95.00, 60),
    ('SRV-REV-002', 'Revisão Geral Completa', 'Desmontagem completa, limpeza química, lubrificação de cubos, caixa de direção e movimento central + ajustes finos.', 220.00, 180),
    ('SRV-FRE-001', 'Sangria de Freio Hidráulico (por freio)', 'Substituição completa do fluido hidráulico, remoção de bolhas e alinhamento da pinça.', 75.00, 40),
    ('SRV-FRE-002', 'Troca e Regulagem de Pastilhas / Sapatas', 'Substituição de pastilhas ou sapatas de freio e ajuste de curso.', 35.00, 20),
    ('SRV-ROD-001', 'Alinhamento / Centragem de Roda', 'Ajuste de tensão dos raios no alinhador para correção lateral e radial do aro.', 50.00, 35),
    ('SRV-ROD-002', 'Conversão / Reposição de Selante Tubeless (por roda)', 'Limpeza interna do pneu, revisão de válvula/fita e aplicação de fluido selante.', 55.00, 30),
    ('SRV-TRA-001', 'Regulagem Completa de Câmbios', 'Ajuste de limites H/L, tensão de cabo e alinhamento de gancheira.', 45.00, 25),
    ('SRV-MON-001', 'Montagem de Bicicleta na Caixa', 'Montagem técnica completa, aperto com torquímetro e revisão de entrega.', 140.00, 90)
ON CONFLICT (codigo) DO NOTHING;

-- 4. Exemplo para criação manual do primeiro ADMIN em um banco recém-criado:
-- INSERT INTO usuarios (nome, email, perfil, ativo)
-- VALUES ('Administrador Inicial', 'seu-email@gmail.com', 'ADMIN', TRUE)
-- ON CONFLICT (email) DO NOTHING;

COMMIT;
