from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from src.models.base import FormaPagamento, StatusFinanceiro, StatusVenda
from src.schemas.vendas import VendaDetalheDTO
from src.services.exceptions import RegraNegocioError
from src.utils.formatadores import formatar_moeda_brl

ROTULOS_FORMA_PAGAMENTO_PT: dict[str, str] = {
    FormaPagamento.DINHEIRO.value: "Dinheiro",
    FormaPagamento.PIX.value: "PIX",
    FormaPagamento.CARTAO_DEBITO.value: "Cartão de Débito",
    FormaPagamento.CARTAO_CREDITO.value: "Cartão de Crédito",
    FormaPagamento.BOLETO.value: "Boleto Bancário",
    FormaPagamento.CREDIARIO.value: "Crediário Próprio",
    FormaPagamento.TRANSFERENCIA.value: "Transferência Bancária",
}

MAPA_SUBSTITUICAO_LATIN1: dict[str, str] = {
    "—": "-",
    "–": "-",
    "•": "-",
    "…": "...",
    "“": '"',
    "”": '"',
    "‘": "'",
    "’": "'",
    "\u00a0": " ",
}


def sanitizar_texto_pdf(texto: Optional[str]) -> str:
    """
    Normaliza strings UTF-8 para o repertório Latin-1 (ISO-8859-1) suportado pelas
    fontes nativas do PDF, preservando toda a acentuação do Português (PT-BR).
    """
    if not texto:
        return ""
    limpo = str(texto)
    for origem, destino in MAPA_SUBSTITUICAO_LATIN1.items():
        limpo = limpo.replace(origem, destino)
    return limpo.encode("latin-1", errors="replace").decode("latin-1")


def _formatar_data_br(d: Optional[date]) -> str:
    if d is None:
        return "-"
    return d.strftime("%d/%m/%Y")


def _formatar_data_hora_br(dt: Optional[datetime]) -> str:
    if dt is None:
        return "-"
    return dt.astimezone().strftime("%d/%m/%Y %H:%M")


def _truncar(texto: str, limite: int) -> str:
    s = sanitizar_texto_pdf(texto)
    if len(s) <= limite:
        return s
    return s[: max(1, limite - 3)].rstrip() + "..."


class _DocumentoHorizontePDF(FPDF):
    """Base visual limpa e padronizada para comprovantes da Horizonte Bikes."""

    def __init__(self, titulo_documento: str, codigo_documento: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.titulo_documento = sanitizar_texto_pdf(titulo_documento)
        self.codigo_documento = sanitizar_texto_pdf(codigo_documento)
        self.set_margins(left=14, top=14, right=14)
        self.set_auto_page_break(auto=True, margin=16)
        self.alias_nb_pages()

    def header(self) -> None:
        self.set_text_color(24, 24, 22)
        self.set_font("Helvetica", "B", 13)
        self.cell(
            110,
            6,
            sanitizar_texto_pdf("HORIZONTE BIKES"),
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        self.set_font("Courier", "B", 11)
        self.cell(
            72,
            6,
            self.codigo_documento,
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

        self.set_text_color(92, 90, 85)
        self.set_font("Helvetica", "", 8.5)
        self.cell(
            110,
            5,
            sanitizar_texto_pdf("Comércio de Bicicletas, Peças e Oficina Especializada"),
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        self.set_font("Helvetica", "B", 8.5)
        self.cell(
            72,
            5,
            self.titulo_documento,
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

        self.ln(2)
        self.set_draw_color(201, 196, 185)
        self.set_line_width(0.3)
        self.line(14, self.get_y(), 196, self.get_y())
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_draw_color(223, 219, 210)
        self.set_line_width(0.2)
        self.line(14, self.get_y(), 196, self.get_y())
        self.ln(2)
        self.set_text_color(92, 90, 85)
        self.set_font("Helvetica", "", 7.5)
        self.cell(
            120,
            4,
            sanitizar_texto_pdf(
                "Documento emitido eletronicamente pelo ERP Horizonte Bikes (sem valor fiscal)."
            ),
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        self.cell(
            62,
            4,
            sanitizar_texto_pdf(f"Página {self.page_no()}/{{nb}}"),
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )


def gerar_pdf_comprovante_venda(detalhe: VendaDetalheDTO) -> bytes:
    """
    RN-VEN-04 / RN-GER-04 / RN-AUTH-02:
    Gera em memória os bytes do Comprovante de Venda em PDF exclusivamente para vendas CONCLUIDA,
    exibindo códigos amigáveis (VD-AAAA-NNNN e SKU) sem jamais expor UUIDs ou custos internos.
    """
    if detalhe.status != StatusVenda.CONCLUIDA.value:
        raise RegraNegocioError(
            "O comprovante oficial em PDF só está disponível para vendas concluídas."
        )

    pdf = _DocumentoHorizontePDF(
        titulo_documento="COMPROVANTE DE VENDA",
        codigo_documento=detalhe.codigo,
    )
    pdf.add_page()

    # 1. Bloco de Identificação da Operação e Cliente
    pdf.set_fill_color(239, 236, 230)
    pdf.set_text_color(24, 24, 22)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(
        182,
        6,
        sanitizar_texto_pdf("  DADOS DO ATENDIMENTO E CLIENTE"),
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(1.5)

    data_ref = _formatar_data_hora_br(detalhe.concluida_em or detalhe.criado_em)
    forma_rotulo = ROTULOS_FORMA_PAGAMENTO_PT.get(
        detalhe.forma_pagamento or "", detalhe.forma_pagamento or "-"
    )

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(28, 5, sanitizar_texto_pdf("Data/Hora:"), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(63, 5, sanitizar_texto_pdf(data_ref), new_x=XPos.RIGHT, new_y=YPos.TOP)

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(28, 5, sanitizar_texto_pdf("Vendedor(a):"), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(
        63,
        5,
        _truncar(detalhe.vendedor_nome, 36),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    doc_cliente = detalhe.cliente_documento or "Não informado"
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(28, 5, sanitizar_texto_pdf("Cliente:"), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(
        63,
        5,
        _truncar(detalhe.cliente_nome, 36),
        new_x=XPos.RIGHT,
        new_y=YPos.TOP,
    )

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(28, 5, sanitizar_texto_pdf("CPF / CNPJ:"), new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_font("Courier", "", 8.5)
    pdf.cell(
        63,
        5,
        sanitizar_texto_pdf(doc_cliente),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    if detalhe.cliente_telefone or detalhe.cliente_email:
        contato_partes = [
            p for p in (detalhe.cliente_telefone, detalhe.cliente_email) if p
        ]
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(28, 5, sanitizar_texto_pdf("Contato:"), new_x=XPos.RIGHT, new_y=YPos.TOP)
        pdf.set_font("Helvetica", "", 8.5)
        pdf.cell(
            154,
            5,
            _truncar(" | ".join(contato_partes), 85),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    pdf.ln(3)

    # 2. Tabela de Itens Vendidos (Largura útil total = 182 mm)
    pdf.set_fill_color(239, 236, 230)
    pdf.set_draw_color(201, 196, 185)
    pdf.set_line_width(0.2)
    pdf.set_font("Helvetica", "B", 8)

    pdf.cell(28, 6.5, "SKU", border="TB", fill=True, new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(
        76,
        6.5,
        sanitizar_texto_pdf("Descrição do Item"),
        border="TB",
        fill=True,
        new_x=XPos.RIGHT,
        new_y=YPos.TOP,
    )
    pdf.cell(
        12,
        6.5,
        "Un.",
        border="TB",
        align="C",
        fill=True,
        new_x=XPos.RIGHT,
        new_y=YPos.TOP,
    )
    pdf.cell(
        14,
        6.5,
        "Qtd.",
        border="TB",
        align="R",
        fill=True,
        new_x=XPos.RIGHT,
        new_y=YPos.TOP,
    )
    pdf.cell(
        26,
        6.5,
        sanitizar_texto_pdf("Preço Unit."),
        border="TB",
        align="R",
        fill=True,
        new_x=XPos.RIGHT,
        new_y=YPos.TOP,
    )
    pdf.cell(
        26,
        6.5,
        "Subtotal",
        border="TB",
        align="R",
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    pdf.set_draw_color(223, 219, 210)
    for item in detalhe.itens:
        pdf.set_font("Courier", "", 8)
        pdf.cell(
            28,
            6,
            _truncar(item.produto_sku, 16),
            border="B",
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        pdf.set_font("Helvetica", "", 8)
        pdf.cell(
            76,
            6,
            _truncar(item.produto_nome, 44),
            border="B",
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        pdf.cell(
            12,
            6,
            _truncar(item.produto_unidade, 5),
            border="B",
            align="C",
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        pdf.set_font("Courier", "", 8)
        pdf.cell(
            14,
            6,
            str(item.quantidade),
            border="B",
            align="R",
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        pdf.cell(
            26,
            6,
            sanitizar_texto_pdf(formatar_moeda_brl(item.preco_unitario)),
            border="B",
            align="R",
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        pdf.cell(
            26,
            6,
            sanitizar_texto_pdf(formatar_moeda_brl(item.subtotal)),
            border="B",
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    pdf.ln(3)

    # 3. Quadro de Totais e Pagamento
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(130, 5.5, "", new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(26, 5.5, "Subtotal:", align="R", new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.set_font("Courier", "", 8.5)
    pdf.cell(
        26,
        5.5,
        sanitizar_texto_pdf(formatar_moeda_brl(detalhe.subtotal)),
        align="R",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    if detalhe.desconto > Decimal("0.00"):
        perc_str = f"{detalhe.percentual_desconto:.2f}".replace(".", ",")
        pdf.set_font("Helvetica", "", 8.5)
        pdf.cell(118, 5.5, "", new_x=XPos.RIGHT, new_y=YPos.TOP)
        pdf.cell(
            38,
            5.5,
            sanitizar_texto_pdf(f"Desconto ({perc_str}%):"),
            align="R",
            new_x=XPos.RIGHT,
            new_y=YPos.TOP,
        )
        pdf.set_font("Courier", "", 8.5)
        pdf.cell(
            26,
            5.5,
            sanitizar_texto_pdf(f"- {formatar_moeda_brl(detalhe.desconto)}"),
            align="R",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(130, 7, "", new_x=XPos.RIGHT, new_y=YPos.TOP)
    pdf.cell(
        26,
        7,
        "TOTAL FINAL:",
        border="T",
        align="R",
        new_x=XPos.RIGHT,
        new_y=YPos.TOP,
    )
    pdf.set_font("Courier", "B", 10)
    pdf.cell(
        26,
        7,
        sanitizar_texto_pdf(formatar_moeda_brl(detalhe.valor_total)),
        border="T",
        align="R",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    pdf.ln(3)

    # 4. Condição de Pagamento e Parcelas
    pdf.set_fill_color(239, 236, 230)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(
        182,
        6,
        sanitizar_texto_pdf(
            f"  CONDIÇÃO DE PAGAMENTO: {forma_rotulo.upper()} ({detalhe.numero_parcelas}x)"
        ),
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(1.5)

    parcelas_ativas = [
        p for p in detalhe.parcelas if p.status != StatusFinanceiro.CANCELADO.value
    ]
    if parcelas_ativas:
        for p in parcelas_ativas:
            sit = (
                f"Liquidado em {_formatar_data_br(p.data_pagamento)}"
                if p.status == StatusFinanceiro.PAGO.value
                else "A vencer"
            )
            pdf.set_font("Courier", "", 8)
            pdf.cell(
                32,
                5,
                sanitizar_texto_pdf(f"Parcela {p.numero_parcela}/{p.total_parcelas}"),
                new_x=XPos.RIGHT,
                new_y=YPos.TOP,
            )
            pdf.cell(
                48,
                5,
                sanitizar_texto_pdf(f"Venc.: {_formatar_data_br(p.data_vencimento)}"),
                new_x=XPos.RIGHT,
                new_y=YPos.TOP,
            )
            pdf.cell(
                38,
                5,
                sanitizar_texto_pdf(formatar_moeda_brl(p.valor_original)),
                align="R",
                new_x=XPos.RIGHT,
                new_y=YPos.TOP,
            )
            pdf.set_font("Helvetica", "", 8)
            pdf.cell(
                64,
                5,
                sanitizar_texto_pdf(f"   {sit}"),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )

    if detalhe.observacoes:
        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(
            182,
            4.5,
            sanitizar_texto_pdf("Observações:"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(
            182,
            4.5,
            sanitizar_texto_pdf(detalhe.observacoes),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    return bytes(pdf.output())
