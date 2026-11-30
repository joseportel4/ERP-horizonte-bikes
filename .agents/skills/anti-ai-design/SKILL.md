---
name: anti-ai-design
description: Diretrizes de UI/UX para criar interfaces autorais e limpas, eliminando padrões genéricos de IA. Ative sempre ao criar, estilizar ou refatorar telas, componentes, formulários ou dashboards.
---

# Diretrizes de Design 

Antes de escrever qualquer código de interface, apresente em 3 a 4 linhas a direção visual escolhida (paleta, tipografia e densidade do layout) e aplique rigorosamente as regras abaixo.

## O que evitar
- **Paleta clichê:** proibido usar fundo escuro azulado (`#0f172a`) combinado com gradientes roxo/azul neon.
- **Excesso de cards:** não coloque card dentro de card nem envolva toda seção em caixas com borda grossa e sombra pesada. Prefira espaço em branco, alinhamento em grade e divisores sutis de 1px.
- **Enfeites artificiais:** não use emojis ou ícones decorativos (como ✨ ou 🚀) em títulos, botões ou listas.
- **Textos genéricos:** nunca use frases vazias ("Potencialize sua produtividade", "Tudo em um só lugar"). Escreva rótulos e mensagens realistas para o contexto da aplicação.

## O que aplicar
- **Paleta contida:** defina 1 cor de fundo principal, 1 cor de superfície secundária, 1 cor de texto com alto contraste e apenas 1 cor de destaque (accent) reservada para o botão ou ação primária.
- **Hierarquia tipográfica clara:** use no máximo 2 famílias de fonte, diferenciando títulos, corpo e dados/rótulos por tamanho, peso e contraste de cor.
- **Densidade adequada:** telas de sistema e dashboards devem priorizar leitura rápida, tabelas/listas bem alinhadas e bom aproveitamento de espaço — não blocos gigantes de landing page.
- **Estados completos:** estilize `hover`, `focus-visible`, `disabled`, carregamento (`loading`) e estado vazio (quando não há dados).