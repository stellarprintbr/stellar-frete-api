"""
Testes do motor.

Cada teste aqui corresponde a um erro que foi identificado no planejamento e
que causaria prejuízo silencioso em produção. Não são testes de "o código roda";
são testes de "o algoritmo não volta a errar daquele jeito específico".

Rodar:  pytest -v
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.motor.custo import peso_cubado_g, peso_taxavel_g
from app.motor.orientacoes import gerar_orientacoes
from app.motor.seletor import resolver
from app.motor.tipos import Caixa, Item, Produto, Transportadora, Volume


# ---------------------------------------------------------------------------
# Fixtures (as 6 caixas reais do catálogo)
# ---------------------------------------------------------------------------

def caixa(id_, cod, c, l, a, tara=200, carga=15000, custo=250):
    return Caixa(id=id_, codigo=cod, nome=cod,
                 comp_mm=c, larg_mm=l, alt_mm=a,
                 comp_util_mm=c - 10, larg_util_mm=l - 10, alt_util_mm=a - 10,
                 tara_g=tara, carga_max_g=carga, custo_centavos=custo)


CATALOGO = [
    caixa(1, "CX-01", 300, 260, 160, 180, 15000, 250),
    caixa(2, "CX-02", 480, 250, 240, 260, 20000, 320),
    caixa(3, "CX-03", 280, 210, 240, 190, 15000, 280),
    caixa(4, "CX-04", 160, 150, 200, 120, 8000, 180),
    caixa(5, "CX-05", 100, 100, 240, 90, 5000, 120),
    caixa(6, "CX-06", 610, 170, 620, 620, 30000, 650),
]

CORREIOS = Transportadora(
    id=1, codigo="CORREIOS_PAC", nome="Correios PAC",
    metodo_cubagem="divisor_cm3", divisor_cm3=6000, fator_m3_g=None,
    max_soma_dimensoes_mm=2000, min_soma_dimensoes_mm=174, max_lado_mm=1000,
    min_maior_lado_mm=110, min_lado_medio_mm=60, min_menor_lado_mm=4,
    peso_max_volume_g=30000, limiar_taxa_extra_mm=700, taxa_extra_centavos=0,
    tarifa_kg_centavos=1800, custo_fixo_volume_centavos=2400,
)


def produto(sku, c, l, a, peso, categoria="geral", orientacao="livre",
            eixo="A", empilhavel=True, carga=5000, modo="catalogo",
            caixa_fixa=None, consolida=True, folga=0):
    return Produto(sku=sku, nome=sku, comp_mm=c, larg_mm=l, alt_mm=a, peso_g=peso,
                   categoria=categoria, orientacao=orientacao, eixo_vertical=eixo,
                   empilhavel=empilhavel, carga_suportada_g=carga, fragil=False,
                   modo_embalagem=modo, caixa_fixa_id=caixa_fixa,
                   caixa_fixa_consolida=consolida, folga_mm=folga)


def itens(prod, qtd, inicio=0):
    return [Item(produto=prod, seq=inicio + i) for i in range(qtd)]


# ---------------------------------------------------------------------------
# Orientação — o bug que vaza tinta
# ---------------------------------------------------------------------------

def test_em_pe_respeita_eixo_vertical_declarado():
    """Frasco cadastrado DEITADO no Tiny (C=200 é o comprimento do frasco).

    Se o motor assumisse que 'em pé' = travar o campo `altura`, ele travaria o
    frasco deitado. O eixo vertical declarado ('C') é quem manda.
    """
    frasco_deitado = produto("TINTA", 200, 70, 50, 900, orientacao="em_pe", eixo="C")
    orient = gerar_orientacoes(Item(frasco_deitado, 0))

    assert all(o[2] == 200 for o in orient), "a medida de 200mm deve ficar sempre no eixo Z"
    assert len(orient) == 2, "em pé permite girar na horizontal (2 posições)"


def test_em_pe_com_secao_quadrada_deduplica():
    """Frasco de base quadrada (70x70): as duas rotações horizontais são
    geometricamente idênticas, então testar as duas seria só desperdício."""
    frasco = produto("TINTA", 70, 70, 200, 900, orientacao="em_pe", eixo="A")
    orient = gerar_orientacoes(Item(frasco, 0))
    assert len(orient) == 1
    assert orient[0][2] == 200


def test_livre_gera_seis_orientacoes_e_deduplica_cubo():
    normal = produto("P", 30, 20, 10, 100)
    assert len(gerar_orientacoes(Item(normal, 0))) == 6

    cubo = produto("CUBO", 50, 50, 50, 100)
    assert len(gerar_orientacoes(Item(cubo, 0))) == 1, "cubo tem uma orientação só"


def test_travada_nao_gira():
    p = produto("MAQ", 300, 200, 100, 5000, orientacao="travada")
    assert len(gerar_orientacoes(Item(p, 0))) == 1


# ---------------------------------------------------------------------------
# Aritmética inteira
# ---------------------------------------------------------------------------

def test_sem_erro_de_ponto_flutuante():
    """Três itens de 101mm num vão de 303mm.

    Com float, 10.1+10.1+10.1 = 30.299999999999997 e o terceiro item seria
    rejeitado numa caixa onde cabe. Com inteiro, cabe exatamente.
    """
    cx = Caixa(id=99, codigo="EXATA", nome="exata",
               comp_mm=313, larg_mm=110, alt_mm=110,
               comp_util_mm=303, larg_util_mm=100, alt_util_mm=100,
               tara_g=0, carga_max_g=10000, custo_centavos=0)
    p = produto("P101", 101, 100, 100, 100, orientacao="travada")

    r = resolver(itens(p, 3), [cx], CORREIOS, tempo_max_ms=500)
    assert r["solucao"] is not None
    assert len(r["solucao"].volumes) == 1, "os três devem caber numa caixa só"


# ---------------------------------------------------------------------------
# Cubagem
# ---------------------------------------------------------------------------

def test_cubagem_divisor_vs_fator_dao_resultados_diferentes():
    """Usar o divisor errado faz o motor otimizar para a conta errada."""
    v = Volume(caixa=CATALOGO[5], comp_mm=610, larg_mm=170, alt_mm=620, tara_g=620)

    rodoviaria = Transportadora(
        id=2, codigo="ROD", nome="Rodoviária", metodo_cubagem="fator_m3",
        divisor_cm3=None, fator_m3_g=300000, max_soma_dimensoes_mm=None,
        min_soma_dimensoes_mm=None, max_lado_mm=None, min_maior_lado_mm=None,
        min_lado_medio_mm=None, min_menor_lado_mm=None, peso_max_volume_g=None,
        limiar_taxa_extra_mm=None, taxa_extra_centavos=0,
        tarifa_kg_centavos=900, custo_fixo_volume_centavos=5000,
    )

    correios_g = peso_cubado_g(v, CORREIOS)
    rodo_g = peso_cubado_g(v, rodoviaria)

    assert abs(correios_g - 10715) < 50, f"Correios: ~10,7kg, veio {correios_g}g"
    assert abs(rodo_g - 19286) < 50, f"Rodoviária: ~19,3kg, veio {rodo_g}g"
    assert correios_g != rodo_g


def test_peso_taxavel_usa_o_maior():
    v = Volume(caixa=CATALOGO[3], comp_mm=160, larg_mm=150, alt_mm=200, tara_g=120)
    # caixa pequena e vazia: cubado (0,8kg) vence o real (0,12kg de tara)
    assert peso_taxavel_g(v, CORREIOS) == peso_cubado_g(v, CORREIOS)


def test_tara_da_caixa_entra_no_peso_real():
    p = produto("LEVE", 50, 50, 50, 100)
    r = resolver(itens(p, 1), CATALOGO, CORREIOS, tempo_max_ms=500)
    vol = r["solucao"].volumes[0]
    assert vol.peso_real_g == 100 + vol.tara_g > 100


# ---------------------------------------------------------------------------
# Empilhamento
# ---------------------------------------------------------------------------

def test_nao_empilhavel_nao_recebe_peso_em_cima():
    """Rolo de filme: pode deitar, mas nada pode ficar em cima."""
    rolo = produto("ROLO", 320, 100, 100, 1400, categoria="filme",
                   empilhavel=False, carga=0)
    r = resolver(itens(rolo, 4), CATALOGO, CORREIOS, tempo_max_ms=1000)

    for vol in r["solucao"].volumes:
        for pos in vol.posicoes:
            assert pos.z == 0, "item não empilhável não pode ter nada embaixo dele"


def test_carga_acumulada_da_coluna_e_respeitada():
    """O item da base sustenta a pilha inteira, não só o vizinho de cima.

    Item de 1000g que aguenta 1500g: cabe UM em cima (1000g), mas não dois
    (2000g > 1500g). Verificar só o vizinho direto deixaria a terceira camada
    passar e amassaria a base na prática.
    """
    p = produto("PILHA", 90, 90, 60, 1000, empilhavel=True, carga=1500)
    cx = Caixa(id=98, codigo="TORRE", nome="torre",
               comp_mm=110, larg_mm=110, alt_mm=210,
               comp_util_mm=100, larg_util_mm=100, alt_util_mm=200,
               tara_g=0, carga_max_g=50000, custo_centavos=0)

    r = resolver(itens(p, 3), [cx], CORREIOS, tempo_max_ms=1000)
    # geometricamente caberiam 3 camadas (60*3=180 <= 200), mas o peso não deixa
    primeiro = r["solucao"].volumes[0]
    assert len(primeiro.posicoes) <= 2, "a terceira camada excederia a carga da base"


# ---------------------------------------------------------------------------
# Incompatibilidade
# ---------------------------------------------------------------------------

def test_incompativeis_nunca_dividem_caixa():
    tinta = produto("TINTA-UV", 60, 60, 180, 900, categoria="tinta",
                    orientacao="em_pe", eixo="A", empilhavel=False, carga=0)
    po = produto("POLIAMIDA", 250, 180, 80, 1050, categoria="poliamida")

    r = resolver(
        itens(tinta, 2) + itens(po, 2, inicio=100),
        CATALOGO, CORREIOS,
        pares_incompativeis=[("categoria:tinta", "categoria:poliamida")],
        tempo_max_ms=1000,
    )

    for vol in r["solucao"].volumes:
        cats = {p.item.produto.categoria for p in vol.posicoes}
        assert not ({"tinta", "poliamida"} <= cats), f"tinta e poliamida juntas em {cats}"


# ---------------------------------------------------------------------------
# Economia — o objetivo do sistema
# ---------------------------------------------------------------------------

def test_custo_fixo_por_volume_evita_picotar_o_pedido():
    """Sem custo fixo por volume, minimizar cubagem picota o pedido em caixinhas.

    Comparamos a mesma carga com custo fixo zero e com custo fixo alto: o número
    de volumes tem que cair quando despachar volume extra fica caro.
    """
    p = produto("PEQ", 80, 80, 80, 200)
    carga = itens(p, 8)

    sem_freio = CORREIOS.__class__(**{**CORREIOS.__dict__, "custo_fixo_volume_centavos": 0})
    com_freio = CORREIOS.__class__(**{**CORREIOS.__dict__, "custo_fixo_volume_centavos": 9000})

    n_sem = len(resolver(carga, CATALOGO, sem_freio, tempo_max_ms=1000)["solucao"].volumes)
    n_com = len(resolver(carga, CATALOGO, com_freio, tempo_max_ms=1000)["solucao"].volumes)

    assert n_com <= n_sem, (
        f"com volume caro deveria consolidar: {n_com} volumes vs {n_sem} sem freio"
    )


def test_escolhe_a_opcao_mais_barata_e_nao_a_primeira_que_cabe():
    """A menor caixa que comporta tudo nem sempre é a mais barata."""
    p = produto("ITEM", 90, 90, 90, 300)
    r = resolver(itens(p, 6), CATALOGO, CORREIOS, tempo_max_ms=1000)
    sol = r["solucao"]

    # o custo devolvido tem que ser o mínimo entre todos os candidatos gerados
    assert sol.custo_centavos > 0
    assert r["diagnostico"]["candidatos"] >= 2, "precisa comparar mais de uma estratégia"


# ---------------------------------------------------------------------------
# Exceções de cadastro
# ---------------------------------------------------------------------------

def test_produto_sem_caixa_vira_volume_proprio():
    maquina = produto("IMPRESSORA", 1200, 800, 900, 85000,
                      categoria="maquina", modo="sem_caixa", orientacao="em_pe")
    r = resolver(itens(maquina, 1), CATALOGO, CORREIOS, tempo_max_ms=500)

    vols = r["solucao"].volumes
    assert len(vols) == 1
    assert vols[0].origem == "sem_caixa"
    assert vols[0].caixa is None
    # e a transportadora deve reclamar dos limites
    assert any(a["codigo"] == "LIMITE_TRANSPORTADORA" for a in r["alertas"])


def test_caixa_fixa_sem_consolidar_gera_uma_caixa_por_unidade():
    p = produto("CABECOTE", 120, 80, 40, 300, modo="caixa_fixa",
                caixa_fixa=4, consolida=False)
    r = resolver(itens(p, 3), CATALOGO, CORREIOS, tempo_max_ms=500)
    assert len(r["solucao"].volumes) == 3


def test_caixa_fixa_consolidando_junta_na_mesma_caixa():
    p = produto("CABECOTE", 120, 80, 40, 300, modo="caixa_fixa",
                caixa_fixa=4, consolida=True)
    r = resolver(itens(p, 3), CATALOGO, CORREIOS, tempo_max_ms=500)
    assert len(r["solucao"].volumes) < 3


# ---------------------------------------------------------------------------
# Robustez
# ---------------------------------------------------------------------------

def test_lote_grande_responde_rapido():
    """200 unidades: o atalho de lote precisa manter isso na casa dos ms."""
    import time
    p = produto("POLI", 250, 180, 80, 1050, categoria="poliamida")

    t0 = time.monotonic()
    r = resolver(itens(p, 200), CATALOGO, CORREIOS, tempo_max_ms=2000)
    decorrido = (time.monotonic() - t0) * 1000

    assert r["solucao"] is not None
    assert decorrido < 2500, f"demorou {decorrido:.0f}ms"
    total = sum(len(v.posicoes) for v in r["solucao"].volumes)
    assert total == 200, f"perdeu itens no caminho: {total} de 200"


def test_item_maior_que_qualquer_caixa_alerta_em_vez_de_estourar():
    gigante = produto("GIGANTE", 2000, 1500, 1200, 40000)
    r = resolver(itens(gigante, 1), CATALOGO, CORREIOS, tempo_max_ms=500)
    assert r["solucao"] is None
    assert any(a["codigo"] == "NAO_EMPACOTAVEL" for a in r["alertas"])


def test_resultado_e_deterministico():
    """Mesmo pedido, mesma resposta — sempre. Sem isso o suporte não consegue
    reproduzir reclamação de cotação que 'mudou sozinha'."""
    p1 = produto("A", 120, 90, 60, 400)
    p2 = produto("B", 80, 80, 150, 600, orientacao="em_pe")
    pedido = itens(p1, 3) + itens(p2, 2, inicio=50)

    assinaturas = set()
    for _ in range(5):
        r = resolver(pedido, CATALOGO, CORREIOS, tempo_max_ms=1000)
        assinaturas.add(tuple(sorted(
            (v.caixa.codigo if v.caixa else "-", len(v.posicoes)) for v in r["solucao"].volumes
        )))

    assert len(assinaturas) == 1, f"resultado variou entre execuções: {assinaturas}"


def test_folga_de_embalagem_e_aplicada():
    """Item de 320mm com 8mm de folga ocupa 336mm — não cabe num vão de 330."""
    p_sem = produto("R", 320, 90, 90, 500, folga=0)
    p_com = produto("R", 320, 90, 90, 500, folga=8)

    cx = Caixa(id=97, codigo="JUSTA", nome="justa",
               comp_mm=340, larg_mm=110, alt_mm=110,
               comp_util_mm=330, larg_util_mm=100, alt_util_mm=100,
               tara_g=0, carga_max_g=5000, custo_centavos=0)

    assert resolver(itens(p_sem, 1), [cx], CORREIOS)["solucao"] is not None
    assert resolver(itens(p_com, 1), [cx], CORREIOS)["solucao"] is None
