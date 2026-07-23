"""
Payload autocontido — cotação sem depender do banco.

O banco (Postgres) existe pra três coisas: persistir o catálogo entre chamadas,
alimentar o admin, e cachear resultado. Nenhuma dessas é necessária pra
CALCULAR uma cotação. Este módulo permite mandar, na própria requisição,
tudo que o motor precisa: as caixas disponíveis, os produtos do pedido (com
suas regras) e, opcionalmente, a transportadora — e o cálculo roda inteiro em
memória, sem tocar em conexão nenhuma.

Unidades no payload ficam em cm/kg/reais (mais natural pra quem está montando
o JSON à mão ou vindo de outro sistema); a conversão pra mm/g/centavos —
que é o que o motor usa internamente — acontece aqui, num lugar só.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator

from .motor.tipos import Caixa, Produto, Transportadora


def _cm_mm(v: Optional[float]) -> Optional[int]:
    return None if v is None else int(round(v * 10))


def _kg_g(v: Optional[float]) -> int:
    return int(round((v or 0) * 1000))


def _reais_centavos(v: Optional[float]) -> int:
    return int(round((v or 0) * 100))


# ---------------------------------------------------------------------------
# Modelos de entrada
# ---------------------------------------------------------------------------

class CaixaPayload(BaseModel):
    codigo: str = Field(..., min_length=1)
    nome: Optional[str] = None
    comprimento_cm: float = Field(..., gt=0)
    largura_cm: float = Field(..., gt=0)
    altura_cm: float = Field(..., gt=0)

    # Duas formas de informar o vão interno — use uma ou outra:
    #
    # 1) espessura_parede_cm: você só sabe a espessura do papelão (o caso
    #    comum). O vão útil é calculado automaticamente descontando a parede
    #    dos dois lados de cada eixo: útil = externa - 2×espessura.
    #
    # 2) comprimento_util_cm / largura_util_cm / altura_util_cm: você já mediu
    #    o vão interno direto (útil quando a caixa não tem parede uniforme,
    #    ou tem reforço que consome espaço diferente por eixo). Se informado,
    #    tem PRIORIDADE sobre espessura_parede_cm.
    #
    # Se nenhum dos dois vier, assume útil = externa (impreciso — a parede
    # ocupa espaço de verdade — mas evita obrigar o campo pra quem só quer
    # testar rápido).
    espessura_parede_cm: Optional[float] = Field(None, ge=0)
    comprimento_util_cm: Optional[float] = Field(None, gt=0)
    largura_util_cm: Optional[float] = Field(None, gt=0)
    altura_util_cm: Optional[float] = Field(None, gt=0)

    peso_tara_kg: float = Field(0, ge=0)
    carga_max_kg: float = Field(..., gt=0)
    custo_reais: float = Field(0, ge=0)
    prioridade: int = 0


class RegraProdutoPayload(BaseModel):
    orientacao: str = "livre"
    eixo_vertical: str = "A"
    empilhavel: bool = True
    carga_suportada_kg: float = Field(0, ge=0)
    modo_embalagem: str = "catalogo"
    caixa_fixa_codigo: Optional[str] = None
    caixa_fixa_consolida: bool = True
    folga_mm: int = Field(0, ge=0)

    @field_validator("orientacao")
    @classmethod
    def _valida_orientacao(cls, v):
        permitidas = {"livre", "em_pe", "deitado", "travada"}
        if v not in permitidas:
            raise ValueError(f"orientacao deve ser uma de {sorted(permitidas)}, veio '{v}'")
        return v

    @field_validator("eixo_vertical")
    @classmethod
    def _valida_eixo(cls, v):
        if v.upper() not in {"C", "L", "A"}:
            raise ValueError("eixo_vertical deve ser 'C', 'L' ou 'A'")
        return v.upper()

    @field_validator("modo_embalagem")
    @classmethod
    def _valida_modo(cls, v):
        permitidos = {"catalogo", "caixa_fixa", "sem_caixa"}
        if v not in permitidos:
            raise ValueError(f"modo_embalagem deve ser um de {sorted(permitidos)}, veio '{v}'")
        return v


class ProdutoPayload(BaseModel):
    sku: str = Field(..., min_length=1)
    nome: Optional[str] = None
    comprimento_cm: float = Field(..., gt=0)
    largura_cm: float = Field(..., gt=0)
    altura_cm: float = Field(..., gt=0)
    peso_kg: float = Field(..., gt=0)
    categoria: str = "geral"
    regra: RegraProdutoPayload = Field(default_factory=RegraProdutoPayload)


class TransportadoraPayload(BaseModel):
    """Todos os campos têm um padrão razoável (perfil parecido com Correios
    PAC, sem custo). Se você não informar tarifa nem custo fixo, o resultado
    é geometricamente correto mas o custo sai zerado — o endpoint avisa disso
    num alerta, porque custo zero silencioso é o tipo de coisa que passa
    despercebida até a fatura chegar."""
    codigo: str = "PAYLOAD"
    nome: str = "Transportadora informada na requisição"
    metodo_cubagem: str = "divisor_cm3"
    divisor_cm3: Optional[int] = 6000
    fator_m3_kg: Optional[float] = None
    max_soma_dimensoes_cm: Optional[float] = None
    min_soma_dimensoes_cm: Optional[float] = None
    max_lado_cm: Optional[float] = None
    min_maior_lado_cm: Optional[float] = None
    min_lado_medio_cm: Optional[float] = None
    min_menor_lado_cm: Optional[float] = None
    peso_max_volume_kg: Optional[float] = None
    limiar_taxa_extra_cm: Optional[float] = None
    taxa_extra_reais: float = 0
    tarifa_kg_reais: float = 0
    custo_fixo_volume_reais: float = 0

    @field_validator("metodo_cubagem")
    @classmethod
    def _valida_metodo(cls, v):
        if v not in {"divisor_cm3", "fator_m3"}:
            raise ValueError("metodo_cubagem deve ser 'divisor_cm3' ou 'fator_m3'")
        return v


class IncompatibilidadePayload(BaseModel):
    """Ex.: {"a": "categoria:tinta", "b": "categoria:poliamida"}"""
    a: str
    b: str


# ---------------------------------------------------------------------------
# Conversores payload -> tipos do motor
# ---------------------------------------------------------------------------

def transportadora_do_payload(tp: TransportadoraPayload) -> Transportadora:
    return Transportadora(
        id=0, codigo=tp.codigo, nome=tp.nome, metodo_cubagem=tp.metodo_cubagem,
        divisor_cm3=tp.divisor_cm3,
        fator_m3_g=_kg_g(tp.fator_m3_kg) if tp.fator_m3_kg is not None else None,
        max_soma_dimensoes_mm=_cm_mm(tp.max_soma_dimensoes_cm),
        min_soma_dimensoes_mm=_cm_mm(tp.min_soma_dimensoes_cm),
        max_lado_mm=_cm_mm(tp.max_lado_cm),
        min_maior_lado_mm=_cm_mm(tp.min_maior_lado_cm),
        min_lado_medio_mm=_cm_mm(tp.min_lado_medio_cm),
        min_menor_lado_mm=_cm_mm(tp.min_menor_lado_cm),
        peso_max_volume_g=_kg_g(tp.peso_max_volume_kg) if tp.peso_max_volume_kg is not None else None,
        limiar_taxa_extra_mm=_cm_mm(tp.limiar_taxa_extra_cm),
        taxa_extra_centavos=_reais_centavos(tp.taxa_extra_reais),
        tarifa_kg_centavos=_reais_centavos(tp.tarifa_kg_reais),
        custo_fixo_volume_centavos=_reais_centavos(tp.custo_fixo_volume_reais),
    )


def _resolver_util_cm(externa: float, util_explicita: Optional[float],
                       espessura: Optional[float], eixo: str, codigo: str) -> float:
    """Prioridade: útil explícita > calculada por espessura > igual à externa.

    A validação aqui existe porque uma espessura digitada errada (ex.: em mm
    por engano) pode zerar ou até negativar o vão útil sem avisar — e um vão
    útil ≤ 0 faria TODO produto "não caber" nesta caixa, silenciosamente.
    """
    if util_explicita is not None:
        return util_explicita
    if espessura is not None:
        calculada = externa - 2 * espessura
        if calculada <= 0:
            raise ValueError(
                f"Caixa {codigo}: espessura_parede_cm ({espessura}cm) é grande demais "
                f"para o eixo {eixo} ({externa}cm externo) — o vão interno calculado "
                f"seria {calculada}cm ou menos. Confira se a espessura não foi digitada "
                f"em mm por engano."
            )
        return calculada
    return externa


def caixas_do_payload(lista: list[CaixaPayload]) -> dict[str, Caixa]:
    """Devolve um dict codigo -> Caixa. IDs sintéticos (posição na lista) só
    pra satisfazer o tipo — nada no motor depende do id ser de banco."""
    caixas: dict[str, Caixa] = {}
    for i, cp in enumerate(lista, start=1):
        util_c = _resolver_util_cm(cp.comprimento_cm, cp.comprimento_util_cm,
                                    cp.espessura_parede_cm, "comprimento", cp.codigo)
        util_l = _resolver_util_cm(cp.largura_cm, cp.largura_util_cm,
                                    cp.espessura_parede_cm, "largura", cp.codigo)
        util_a = _resolver_util_cm(cp.altura_cm, cp.altura_util_cm,
                                    cp.espessura_parede_cm, "altura", cp.codigo)
        caixas[cp.codigo] = Caixa(
            id=i, codigo=cp.codigo, nome=cp.nome or cp.codigo,
            comp_mm=_cm_mm(cp.comprimento_cm), larg_mm=_cm_mm(cp.largura_cm),
            alt_mm=_cm_mm(cp.altura_cm),
            comp_util_mm=_cm_mm(util_c), larg_util_mm=_cm_mm(util_l), alt_util_mm=_cm_mm(util_a),
            tara_g=_kg_g(cp.peso_tara_kg), carga_max_g=_kg_g(cp.carga_max_kg),
            custo_centavos=_reais_centavos(cp.custo_reais), prioridade=cp.prioridade,
        )
    return caixas


def produtos_do_payload(lista: list[ProdutoPayload], caixas_por_codigo: dict[str, Caixa]) -> dict[str, Produto]:
    produtos: dict[str, Produto] = {}
    for pp in lista:
        r = pp.regra
        caixa_fixa_id = None
        if r.modo_embalagem == "caixa_fixa":
            if not r.caixa_fixa_codigo:
                raise ValueError(f"Produto {pp.sku}: modo_embalagem='caixa_fixa' exige "
                                  f"regra.caixa_fixa_codigo")
            caixa_ref = caixas_por_codigo.get(r.caixa_fixa_codigo)
            if caixa_ref is None:
                raise ValueError(f"Produto {pp.sku}: caixa_fixa_codigo '{r.caixa_fixa_codigo}' "
                                  f"não existe na lista de caixas enviada")
            caixa_fixa_id = caixa_ref.id

        produtos[pp.sku] = Produto(
            sku=pp.sku, nome=pp.nome or pp.sku,
            comp_mm=_cm_mm(pp.comprimento_cm), larg_mm=_cm_mm(pp.largura_cm),
            alt_mm=_cm_mm(pp.altura_cm), peso_g=_kg_g(pp.peso_kg), categoria=pp.categoria,
            orientacao=r.orientacao, eixo_vertical=r.eixo_vertical, empilhavel=r.empilhavel,
            carga_suportada_g=_kg_g(r.carga_suportada_kg), fragil=False,
            modo_embalagem=r.modo_embalagem, caixa_fixa_id=caixa_fixa_id,
            caixa_fixa_consolida=r.caixa_fixa_consolida, folga_mm=r.folga_mm,
        )
    return produtos


def incompatibilidades_do_payload(lista: list[IncompatibilidadePayload]) -> list[tuple[str, str]]:
    return [(i.a, i.b) for i in lista]
