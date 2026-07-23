"""
Configuração via variáveis de ambiente.

Deliberadamente enxuto: esta API não conhece banco de dados, não conhece
Tiny, não conhece nada além de "calcular uma cotação a partir do que veio no
corpo da requisição". Isso é o que a torna embutível em qualquer sistema —
o outro lado só precisa mandar caixas e produtos em JSON.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    # Orçamento de tempo do motor (bin packing 3D é NP-difícil; sem teto, um
    # pedido patológico poderia rodar por minutos). O cliente pode pedir
    # menos que isso por requisição, nunca mais que TEMPO_TETO_MS.
    tempo_max_ms: int = int(os.getenv("TEMPO_MAX_MS", "800"))
    tempo_teto_ms: int = int(os.getenv("TEMPO_TETO_MS", "5000"))

    # Chave estática simples via header X-API-Key. Deixe em branco pra
    # desabilitar (razoável quando a API roda atrás de outro serviço que já
    # faz a própria autenticação).
    api_key: str | None = os.getenv("API_KEY") or None

    # Origens liberadas pro navegador chamar esta API diretamente. "*" libera
    # geral — cômodo pra testar localmente ou embutir em qualquer front-end,
    # mas troque por uma lista real antes de expor a API na internet pública.
    cors_origins: tuple[str, ...] = tuple(
        o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()
    )


config = Config()
