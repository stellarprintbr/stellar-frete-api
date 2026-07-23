"""
Tradução de regra de negócio para geometria.

O ponto sutil deste módulo — e a origem de um bug que vaza tinta de verdade:

"Tinta sempre em pé" não diz nada sobre QUAL campo do cadastro é a vertical.
Um frasco pode estar registrado no Tiny como C=20, L=7, A=7 (alguém mediu ele
deitado na bancada) ou como C=7, L=7, A=20. Se o motor assumir que "em pé"
significa travar o campo `altura` no eixo Z, no primeiro caso ele vai travar o
frasco DEITADO e achar que está obedecendo a regra. Nenhum erro é lançado.

Por isso a regra carrega `eixo_vertical` ('C', 'L' ou 'A'): qual das três
medidas é fisicamente o topo do produto. É esse campo que manda, não o nome.
"""
from __future__ import annotations

from itertools import permutations

from .tipos import Item

# Índices: 0 = comprimento, 1 = largura, 2 = altura
_IDX_EIXO = {"C": 0, "L": 1, "A": 2}
_ROTULO = ("C", "L", "A")

# Cache de permutações (são sempre as mesmas 6, não faz sentido recalcular)
_PERMUTACOES = tuple(permutations((0, 1, 2)))


def indice_vertical(eixo_vertical: str) -> int:
    return _IDX_EIXO.get((eixo_vertical or "A").upper(), 2)


def gerar_orientacoes(item: Item) -> list[tuple[int, int, int, str]]:
    """Devolve as orientações permitidas como (dx, dy, dz, rótulo).

    dx = ocupação no eixo X (comprimento da caixa)
    dy = ocupação no eixo Y (largura da caixa)
    dz = ocupação no eixo Z (altura da caixa)

    A lista é ordenada de forma estável: mesma entrada, mesma saída, sempre.
    """
    dims = item.dims_com_folga_mm
    regra = (item.produto.orientacao or "livre").lower()
    v = indice_vertical(item.produto.eixo_vertical)

    if regra == "travada":
        perms = [(0, 1, 2)]
    elif regra == "em_pe":
        # o eixo vertical do produto TEM que ficar no Z; gira só na horizontal
        perms = [p for p in _PERMUTACOES if p[2] == v]
    elif regra == "deitado":
        # o eixo vertical do produto NÃO pode ficar no Z
        perms = [p for p in _PERMUTACOES if p[2] != v]
    else:  # livre
        perms = list(_PERMUTACOES)

    vistos: set[tuple[int, int, int]] = set()
    saida: list[tuple[int, int, int, str]] = []
    for p in perms:
        trio = (dims[p[0]], dims[p[1]], dims[p[2]])
        if trio in vistos:
            # produto cúbico ou com dois lados iguais gera permutações
            # geometricamente idênticas — testar duas vezes é só desperdício
            continue
        vistos.add(trio)
        rotulo = "".join(_ROTULO[i] for i in p)
        saida.append((trio[0], trio[1], trio[2], rotulo))

    # ordenação estável para determinismo do resultado final
    saida.sort(key=lambda o: (o[0], o[1], o[2], o[3]))
    return saida


def maior_aresta_minima(item: Item) -> int:
    """Menor "maior aresta" entre todas as orientações permitidas.

    Serve pro filtro barato: se nem na melhor orientação a maior aresta do item
    cabe na maior aresta da caixa, a caixa está descartada sem precisar rodar
    packing nenhum.
    """
    return min(max(o[0], o[1], o[2]) for o in gerar_orientacoes(item))


def altura_minima(item: Item) -> int:
    """Menor altura (Z) possível respeitando a regra de orientação.

    Um produto "somente em pé" de 25cm tem altura mínima 25cm — nenhuma caixa
    de 16cm de vão serve, por mais volume que ela tenha sobrando. Este é o
    filtro que a intuição de "cabe porque o volume dá" não pega.
    """
    return min(o[2] for o in gerar_orientacoes(item))
