from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class ResultadoPaginado(Generic[T]):
    """Envelope padrão de paginação SQL (LIMIT / OFFSET) para listagens escaláveis."""

    itens: list[T]
    total: int
    pagina: int
    tamanho_pagina: int

    @property
    def total_paginas(self) -> int:
        if self.tamanho_pagina <= 0:
            return 1
        return max(1, math.ceil(self.total / self.tamanho_pagina))

    @property
    def inicio_intervalo(self) -> int:
        if self.total == 0 or not self.itens:
            return 0
        return (self.pagina - 1) * self.tamanho_pagina + 1

    @property
    def fim_intervalo(self) -> int:
        if self.total == 0 or not self.itens:
            return 0
        return self.inicio_intervalo + len(self.itens) - 1
