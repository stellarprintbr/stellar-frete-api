"""
API HTTP do motor de embalagem — serviço de CÁLCULO PURO.

Contrato: você manda, no corpo da requisição, a lista de produtos do pedido
(nome, dimensões C×L×A, peso, regras de orientação/empilhamento) e o catálogo
de caixas disponíveis. A API devolve quantas caixas usar, o que vai em cada
uma, a posição exata de cada item (layout) e o custo estimado — tudo em JSON.

Isto é deliberado: esta API não conhece banco de dados, não conhece Tiny, não
persiste nada entre chamadas. Ela é uma função — (produtos, caixas) -> layout
— exposta por HTTP. Isso é o que permite embutir ela em qualquer sistema:
Next.js, WordPress, um script Python isolado, outra API. Quem quiser manter
um catálogo cadastrado entre pedidos (produtos, regras, histórico) faz isso
no PRÓPRIO sistema e manda o payload completo a cada chamada — separação de
responsabilidade: esta API resolve geometria e custo, nada além disso.

Princípio da resposta: a API NUNCA falha em silêncio e NUNCA chuta. Se um
item do pedido não tem produto correspondente no payload, ele não entra no
cálculo com dimensão inventada — sai do cálculo e aparece em `alertas`.
"""
from __future__ import annotations

from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

from . import visualizacao
from .config import config
from .motor.custo import peso_cubado_g, peso_taxavel_g
from .motor.seletor import resolver
from .motor.tipos import Item
from .payload import (
    CaixaPayload, IncompatibilidadePayload, ProdutoPayload, TransportadoraPayload,
    caixas_do_payload, incompatibilidades_do_payload, produtos_do_payload,
    transportadora_do_payload,
)


# ---------------------------------------------------------------------------
# Modelos de entrada
# ---------------------------------------------------------------------------

class LinhaPedido(BaseModel):
    sku: str = Field(..., min_length=1, max_length=120)
    quantidade: int = Field(..., ge=1, le=10000)


class Opcoes(BaseModel):
    tempo_max_ms: Optional[int] = Field(None, ge=50)


class PedidoRequest(BaseModel):
    itens: list[LinhaPedido] = Field(..., min_length=1, max_length=500)
    caixas: list[CaixaPayload] = Field(..., min_length=1)
    produtos: list[ProdutoPayload] = Field(..., min_length=1)
    transportadora: Optional[TransportadoraPayload] = None
    incompatibilidades: list[IncompatibilidadePayload] = Field(default_factory=list)
    pedido_ref: Optional[str] = None
    opcoes: Opcoes = Field(default_factory=Opcoes)

    @field_validator("itens")
    @classmethod
    def sem_skus_repetidos(cls, v):
        skus = [i.sku for i in v]
        if len(skus) != len(set(skus)):
            raise ValueError("SKU repetido no pedido: some as quantidades numa linha só")
        return v

    @field_validator("caixas")
    @classmethod
    def sem_caixas_repetidas(cls, v):
        codigos = [c.codigo for c in v]
        if len(codigos) != len(set(codigos)):
            raise ValueError("Código de caixa repetido: cada 'codigo' precisa ser único")
        return v

    @field_validator("produtos")
    @classmethod
    def sem_produtos_repetidos(cls, v):
        skus = [p.sku for p in v]
        if len(skus) != len(set(skus)):
            raise ValueError("SKU de produto repetido na lista 'produtos'")
        return v


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Motor de Embalagem — Cálculo de Cubagem e Layout 3D",
    description=(
        "Serviço de cálculo puro: recebe produtos + catálogo de caixas em JSON, "
        "devolve quantidade de caixas, agrupamento e layout. Sem banco de dados, "
        "sem estado entre chamadas — universal, embutível em qualquer sistema."
    ),
    version="2.0.0",
)

# Sem isso, qualquer chamada feita direto do navegador (o tester.html, ou o
# front-end de qualquer sistema que embuta esta API) é bloqueada antes mesmo
# de chegar aqui — o erro aparece só no console do cliente.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(config.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


def autenticar(x_api_key: str | None = Header(default=None)):
    """Chave estática simples. Se um dia precisar de algo mais forte
    (JWT, OAuth), troca só aqui — o resto do serviço não muda."""
    if config.api_key and x_api_key != config.api_key:
        raise HTTPException(status_code=401, detail="Chave de API inválida ou ausente.")


# ---------------------------------------------------------------------------
# Serialização
# ---------------------------------------------------------------------------

def _mm_para_cm(v: int) -> float:
    return round(v / 10, 1)


def _g_para_kg(v: int) -> float:
    return round(v / 1000, 3)


def serializar(resultado: dict, transp) -> dict:
    solucao = resultado["solucao"]
    alertas = resultado["alertas"]
    diag = resultado["diagnostico"]

    if solucao is None:
        return {"status": "erro", "volumes": [], "resumo": None,
                "alertas": alertas, "diagnostico": diag}

    volumes = []
    for i, v in enumerate(solucao.volumes, start=1):
        volumes.append({
            "sequencia": i,
            "origem": v.origem,
            "caixa": ({"codigo": v.caixa.codigo, "nome": v.caixa.nome} if v.caixa else None),
            "dimensoes_externas_cm": [_mm_para_cm(v.comp_mm), _mm_para_cm(v.larg_mm),
                                      _mm_para_cm(v.alt_mm)],
            "peso_real_kg": _g_para_kg(v.peso_real_g),
            "peso_cubado_kg": _g_para_kg(peso_cubado_g(v, transp)),
            "peso_taxavel_kg": _g_para_kg(peso_taxavel_g(v, transp)),
            "ocupacao_percentual": (
                round(100 * v.volume_ocupado_mm3 / v.caixa.volume_util_mm3, 1)
                if v.caixa and v.caixa.volume_util_mm3 else None
            ),
            "itens": [
                {
                    "sku": p.item.produto.sku,
                    "nome": p.item.produto.nome,
                    "posicao_mm": [p.x, p.y, p.z],
                    "dimensoes_ocupadas_mm": [p.dx, p.dy, p.dz],
                    "orientacao": p.orientacao,
                }
                for p in sorted(v.posicoes, key=lambda p: (p.z, p.y, p.x))
            ],
        })

    status = "parcial" if alertas else "ok"

    return {
        "status": status,
        "volumes": volumes,
        "resumo": {
            "total_volumes": len(volumes),
            "peso_real_total_kg": _g_para_kg(solucao.peso_real_total_g),
            "peso_taxavel_total_kg": _g_para_kg(solucao.peso_taxavel_total_g),
            "custo_estimado_centavos": solucao.custo_centavos,
        },
        "alertas": alertas,
        "diagnostico": diag,
    }


# ---------------------------------------------------------------------------
# O cálculo em si
# ---------------------------------------------------------------------------

def _calcular(pedido: PedidoRequest) -> dict:
    tempo = min(pedido.opcoes.tempo_max_ms or config.tempo_max_ms, config.tempo_teto_ms)
    alertas_entrada: list[dict] = []

    try:
        caixas_por_codigo = caixas_do_payload(pedido.caixas)
        produtos_por_sku = produtos_do_payload(pedido.produtos, caixas_por_codigo)
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    if pedido.transportadora is not None:
        transp = transportadora_do_payload(pedido.transportadora)
    else:
        transp = transportadora_do_payload(TransportadoraPayload())
        alertas_entrada.append({
            "codigo": "TRANSPORTADORA_PADRAO",
            "mensagem": "Nenhuma transportadora informada; usando perfil genérico "
                        "(cubagem ÷6000, sem limites, tarifa e custo fixo ZERO). "
                        "O layout e a escolha de caixas são reais, mas o custo em "
                        "reais não reflete nenhum contrato — informe 'transportadora' "
                        "no corpo da requisição pra isso valer.",
        })

    incompat = incompatibilidades_do_payload(pedido.incompatibilidades)

    itens: list[Item] = []
    seq = 0
    for linha in pedido.itens:
        produto = produtos_por_sku.get(linha.sku)
        if produto is None:
            alertas_entrada.append({
                "codigo": "SKU_NAO_ENCONTRADO", "sku": linha.sku,
                "mensagem": "Este SKU está em 'itens' mas não tem entrada correspondente "
                            "na lista 'produtos' desta requisição.",
            })
            continue
        for _ in range(linha.quantidade):
            itens.append(Item(produto=produto, seq=seq))
            seq += 1

    if not itens:
        return {
            "status": "erro", "volumes": [], "resumo": None,
            "alertas": alertas_entrada + [{
                "codigo": "PEDIDO_VAZIO", "mensagem": "Nenhum item utilizável no pedido.",
            }],
            "diagnostico": {"candidatos": 0, "tempo_ms": 0},
        }

    resultado = resolver(itens, list(caixas_por_codigo.values()), transp,
                         pares_incompativeis=incompat, tempo_max_ms=tempo)
    resultado["alertas"] = alertas_entrada + resultado["alertas"]

    return serializar(resultado, transp)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/v1/saude", tags=["infra"])
def saude():
    """Sempre 200 — este serviço não tem dependência externa nenhuma pra
    verificar. Existe pro health check do seu orquestrador."""
    return {"status": "ok"}


@app.post("/v1/embalar", tags=["motor"], dependencies=[Depends(autenticar)])
def embalar(pedido: PedidoRequest):
    """Calcula a cotação: quantas caixas, o que vai em cada uma, o layout
    exato e o custo estimado. Veja docs/documentacao.html pro contrato
    completo do payload."""
    return _calcular(pedido)


@app.post("/v1/embalar/visualizar", tags=["motor"], dependencies=[Depends(autenticar)],
          response_class=HTMLResponse)
def embalar_visualizar(pedido: PedidoRequest):
    """Mesmo cálculo de /v1/embalar, mas devolve uma página HTML com o layout
    em 3D renderizado a partir das coordenadas reais — não uma ilustração.
    Abra a resposta direto no navegador, ou incorpore num <iframe>."""
    resposta = _calcular(pedido)
    titulo = f"Layout — {pedido.pedido_ref}" if pedido.pedido_ref else "Layout do pedido"
    return HTMLResponse(content=visualizacao.gerar_html(resposta, titulo))
