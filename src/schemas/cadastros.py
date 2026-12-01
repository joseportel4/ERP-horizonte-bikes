from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from src.models.base import TipoItem
from src.utils.formatadores import (
    formatar_telefone_br,
    normalizar_codigo,
    validar_cpf_ou_cnpj,
)

UNIDADES_VALIDAS = ("UN", "PAR", "KIT", "FRASCO", "POTE", "GALAO", "CX")


def _limpar_opcional(valor: Optional[str]) -> Optional[str]:
    if valor is None:
        return None
    limpo = valor.strip()
    return limpo if limpo else None


def _validar_email_opcional(valor: Optional[str]) -> Optional[str]:
    limpo = _limpar_opcional(valor)
    if limpo is None:
        return None
    limpo = limpo.lower()
    if "@" not in limpo or "." not in limpo.split("@")[-1]:
        raise ValueError("E-mail inválido.")
    return limpo


def _converter_decimal(valor: object, nome_campo: str) -> Decimal:
    if isinstance(valor, float):
        valor = str(valor)
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Valor monetário inválido para '{nome_campo}'.") from exc
    return dec


# =============================================================================
# 1. CLIENTES E BICICLETAS
# =============================================================================


class ClienteWriteDTO(BaseModel):
    nome: str
    cpf_cnpj: Optional[str] = None
    telefone: Optional[str] = None
    email: Optional[str] = None
    endereco: Optional[str] = None
    observacoes: Optional[str] = None

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("O nome do cliente deve ter ao menos 2 caracteres.")
        return limpo

    @field_validator("cpf_cnpj")
    @classmethod
    def validar_doc(cls, v: Optional[str]) -> Optional[str]:
        limpo = _limpar_opcional(v)
        if limpo is None:
            return None
        return validar_cpf_ou_cnpj(limpo)

    @field_validator("telefone")
    @classmethod
    def validar_tel(cls, v: Optional[str]) -> Optional[str]:
        return formatar_telefone_br(v)

    @field_validator("email")
    @classmethod
    def validar_mail(cls, v: Optional[str]) -> Optional[str]:
        return _validar_email_opcional(v)

    @field_validator("endereco", "observacoes")
    @classmethod
    def limpar_textos(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class BicicletaWriteDTO(BaseModel):
    cliente_id: uuid.UUID
    marca: str
    modelo: str
    aro: Optional[str] = None
    cor: Optional[str] = None
    numero_serie: Optional[str] = None
    observacoes: Optional[str] = None

    @field_validator("marca", "modelo")
    @classmethod
    def validar_obrigatorios(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("Marca e modelo devem ter ao menos 2 caracteres.")
        return limpo

    @field_validator("aro", "cor", "numero_serie", "observacoes")
    @classmethod
    def limpar_opcionais(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


# =============================================================================
# 2. FORNECEDORES
# =============================================================================


class FornecedorWriteDTO(BaseModel):
    razao_social: str
    nome_fantasia: Optional[str] = None
    cnpj_cpf: str
    contato_nome: Optional[str] = None
    telefone: Optional[str] = None
    email: Optional[str] = None
    observacoes: Optional[str] = None

    @field_validator("razao_social")
    @classmethod
    def validar_razao(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("A razão social deve ter ao menos 2 caracteres.")
        return limpo

    @field_validator("cnpj_cpf")
    @classmethod
    def validar_doc_obrigatorio(cls, v: str) -> str:
        limpo = _limpar_opcional(v)
        if not limpo:
            raise ValueError("O CNPJ ou CPF do fornecedor é obrigatório.")
        return validar_cpf_ou_cnpj(limpo)

    @field_validator("telefone")
    @classmethod
    def validar_tel(cls, v: Optional[str]) -> Optional[str]:
        return formatar_telefone_br(v)

    @field_validator("email")
    @classmethod
    def validar_mail(cls, v: Optional[str]) -> Optional[str]:
        return _validar_email_opcional(v)

    @field_validator("nome_fantasia", "contato_nome", "observacoes")
    @classmethod
    def limpar_opcionais(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


# =============================================================================
# 3. CATEGORIAS, PRODUTOS / INSUMOS E SERVIÇOS
# =============================================================================


class CategoriaProdutoWriteDTO(BaseModel):
    nome: str
    descricao: Optional[str] = None

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("O nome da categoria deve ter ao menos 2 caracteres.")
        return limpo

    @field_validator("descricao")
    @classmethod
    def limpar_desc(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class ProdutoWriteDTO(BaseModel):
    categoria_id: uuid.UUID
    sku: str
    nome: str
    descricao: Optional[str] = None
    tipo_item: TipoItem
    unidade: str = "UN"
    preco_venda: Optional[Decimal] = None
    estoque_minimo: int = 0
    localizacao: Optional[str] = None

    @field_validator("sku")
    @classmethod
    def validar_sku(cls, v: str) -> str:
        return normalizar_codigo(v, "SKU")

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("O nome do produto deve ter ao menos 2 caracteres.")
        return limpo

    @field_validator("unidade")
    @classmethod
    def validar_unidade(cls, v: str) -> str:
        u = v.strip().upper()
        if u not in UNIDADES_VALIDAS:
            raise ValueError(f"Unidade inválida. Escolha entre: {', '.join(UNIDADES_VALIDAS)}.")
        return u

    @field_validator("preco_venda", mode="before")
    @classmethod
    def converter_preco(cls, v: object) -> Optional[Decimal]:
        if v is None or v == "":
            return None
        return _converter_decimal(v, "Preço de venda")

    @field_validator("estoque_minimo")
    @classmethod
    def validar_minimo(cls, v: int) -> int:
        if v < 0:
            raise ValueError("O estoque mínimo não pode ser negativo.")
        return v

    @field_validator("descricao", "localizacao")
    @classmethod
    def limpar_opcionais(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)

    @model_validator(mode="after")
    def validar_regra_tipo_vs_preco(self) -> "ProdutoWriteDTO":
        """RN-CAD-04: REVENDA exige preco_venda > 0; INSUMO_OFICINA exige preco_venda = None."""
        if self.tipo_item == TipoItem.REVENDA:
            if self.preco_venda is None or self.preco_venda <= Decimal("0.00"):
                raise ValueError(
                    "Produtos de REVENDA exigem preço de venda maior que zero."
                )
        elif self.tipo_item == TipoItem.INSUMO_OFICINA:
            self.preco_venda = None
        return self


class ProdutoVisaoDTO(BaseModel):
    """Projeção segura de leitura que oculta custo_medio quando o perfil não tem alçada."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    categoria_id: uuid.UUID
    categoria_nome: str
    sku: str
    nome: str
    descricao: Optional[str]
    tipo_item: str
    unidade: str
    custo_medio: Optional[Decimal]
    preco_venda: Optional[Decimal]
    estoque_atual: int
    estoque_minimo: int
    localizacao: Optional[str]
    ativo: bool


class ServicoWriteDTO(BaseModel):
    codigo: str
    nome: str
    descricao: Optional[str] = None
    preco_base: Decimal
    tempo_estimado_min: Optional[int] = None

    @field_validator("codigo")
    @classmethod
    def validar_codigo(cls, v: str) -> str:
        return normalizar_codigo(v, "Código do serviço")

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("O nome do serviço deve ter ao menos 2 caracteres.")
        return limpo

    @field_validator("preco_base", mode="before")
    @classmethod
    def validar_preco(cls, v: object) -> Decimal:
        dec = _converter_decimal(v, "Preço base")
        if dec <= Decimal("0.00"):
            raise ValueError("O preço base do serviço deve ser maior que zero.")
        return dec

    @field_validator("tempo_estimado_min")
    @classmethod
    def validar_tempo(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v <= 0:
            raise ValueError("O tempo estimado deve ser maior que zero minutos.")
        return v

    @field_validator("descricao")
    @classmethod
    def limpar_desc(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)
