from __future__ import annotations

import re
from decimal import Decimal
from typing import Optional


def validar_cpf(valor: str) -> str:
    """Valida matematicamente um CPF (módulo 11) e retorna no formato XXX.XXX.XXX-XX."""
    if any(ch.isalpha() for ch in valor):
        raise ValueError("CPF inválido: não deve conter letras.")

    digitos = re.sub(r"\D", "", valor)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        raise ValueError("CPF inválido.")

    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    dv1 = (soma1 * 10) % 11
    if dv1 == 10:
        dv1 = 0
    if dv1 != int(digitos[9]):
        raise ValueError("CPF inválido (dígito verificador incorreto).")

    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    dv2 = (soma2 * 10) % 11
    if dv2 == 10:
        dv2 = 0
    if dv2 != int(digitos[10]):
        raise ValueError("CPF inválido (dígito verificador incorreto).")

    return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"


def validar_cnpj(valor: str) -> str:
    """Valida matematicamente um CNPJ (módulo 11) e retorna no formato XX.XXX.XXX/XXXX-XX."""
    if any(ch.isalpha() for ch in valor):
        raise ValueError("CNPJ inválido: não deve conter letras.")

    digitos = re.sub(r"\D", "", valor)
    if len(digitos) != 14 or len(set(digitos)) == 1:
        raise ValueError("CNPJ inválido.")

    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r1 = sum(int(digitos[i]) * pesos1[i] for i in range(12)) % 11
    dv1 = 0 if r1 < 2 else 11 - r1
    if dv1 != int(digitos[12]):
        raise ValueError("CNPJ inválido (dígito verificador incorreto).")

    pesos2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r2 = sum(int(digitos[i]) * pesos2[i] for i in range(13)) % 11
    dv2 = 0 if r2 < 2 else 11 - r2
    if dv2 != int(digitos[13]):
        raise ValueError("CNPJ inválido (dígito verificador incorreto).")

    return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"


def validar_cpf_ou_cnpj(valor: str) -> str:
    """Aceita CPF (11 dígitos) ou CNPJ (14 dígitos), valida os DVs e retorna formatado."""
    if any(ch.isalpha() for ch in valor):
        raise ValueError("Documento inválido: informe apenas números ou pontuação padrão.")

    digitos = re.sub(r"\D", "", valor)
    if len(digitos) == 11:
        return validar_cpf(valor)
    if len(digitos) == 14:
        return validar_cnpj(valor)
    raise ValueError("Informe um CPF (11 dígitos) ou CNPJ (14 dígitos) válido.")


def formatar_telefone_br(valor: Optional[str]) -> Optional[str]:
    """Normaliza telefones brasileiros (10 ou 11 dígitos) ou retorna None se vazio."""
    if valor is None:
        return None
    limpo = valor.strip()
    if not limpo:
        return None

    digitos = re.sub(r"\D", "", limpo)
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    if len(digitos) < 8 or len(digitos) > 15:
        raise ValueError("Telefone inválido: informe DDD + número (10 ou 11 dígitos).")
    return limpo


def normalizar_codigo(valor: str, nome_campo: str = "Código") -> str:
    """Padroniza SKU e códigos de negócio em maiúsculas sem espaços laterais."""
    limpo = re.sub(r"\s+", "-", valor.strip().upper())
    if len(limpo) < 2:
        raise ValueError(f"{nome_campo} deve possuir ao menos 2 caracteres.")
    return limpo


def formatar_moeda_brl(valor: Optional[Decimal]) -> str:
    """Formata um Decimal como moeda brasileira (ex.: R$ 1.234,56)."""
    if valor is None:
        return "—"
    quantizado = valor.quantize(Decimal("0.01"))
    sinal = "-" if quantizado < 0 else ""
    absoluto = abs(quantizado)
    inteiro, centavos = f"{absoluto:.2f}".split(".")
    inteiro_milhar = f"{int(inteiro):,}".replace(",", ".")
    return f"{sinal}R$ {inteiro_milhar},{centavos}"
