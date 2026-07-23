"""
Atalho de lote homogêneo.

Problema que este módulo resolve: um pedido de 200 unidades do mesmo insumo,
tratado item a item, faz o motor testar 200 itens contra cada espaço livre de
cada caixa candidata. A API trava, o checkout dá timeout, o carrinho é abandonado.

Quando todos os itens são iguais, não é preciso buscar posição nenhuma: dá pra
calcular por divisão inteira quantos cabem por eixo e resolver os 200 de uma vez.
Isso transforma o pior caso de performance no caso mais rápido.
"""
from __future__ import annotations

from .orientacoes import gerar_orientacoes
from .tipos import Caixa, Item, Posicao, Volume


def _camadas_permitidas(produto, nz_geometrico: int) -> int:
    """Quantas camadas o empilhamento realmente permite.

    Não empilhável = 1 camada, ponto. É a tradução literal de "nada pode ficar
    em cima disto" — o rolo de filme amassa.

    Empilhável = limitado pelo que o item da base aguenta. Com carga suportada
    de 500g e item de 1400g, nem uma segunda camada é possível.
    """
    if not produto.empilhavel:
        return 1
    if produto.peso_g <= 0:
        return nz_geometrico
    camadas_acima = produto.carga_suportada_g // produto.peso_g
    return max(1, min(nz_geometrico, camadas_acima + 1))


def capacidade_por_caixa(caixa: Caixa, item_modelo: Item) -> tuple[int, tuple]:
    """Quantas unidades cabem nesta caixa, e com qual arranjo.

    Devolve (capacidade, (nx, ny, nz, dx, dy, dz, rotulo)).
    Capacidade 0 significa que nem uma unidade cabe.
    """
    melhor_cap = 0
    melhor_arranjo: tuple = ()

    for (dx, dy, dz, rotulo) in gerar_orientacoes(item_modelo):
        nx = caixa.comp_util_mm // dx
        ny = caixa.larg_util_mm // dy
        nz = caixa.alt_util_mm // dz
        if nx < 1 or ny < 1 or nz < 1:
            continue

        nz = _camadas_permitidas(item_modelo.produto, nz)
        cap = nx * ny * nz

        # teto de peso da própria caixa
        if item_modelo.peso_g > 0:
            cap = min(cap, caixa.carga_max_g // item_modelo.peso_g)

        if cap > melhor_cap:
            melhor_cap = cap
            melhor_arranjo = (nx, ny, nz, dx, dy, dz, rotulo)

    return melhor_cap, melhor_arranjo


def montar_volume_lote(caixa: Caixa, itens: list[Item], arranjo: tuple) -> Volume:
    """Materializa as posições reais do arranjo em grade.

    O layout precisa vir preenchido mesmo no atalho: é ele que alimenta a tela
    de conferência do expedidor e o visualizador 3D.
    """
    nx, ny, nz, dx, dy, dz, rotulo = arranjo
    volume = Volume(
        caixa=caixa,
        origem="catalogo",
        comp_mm=caixa.comp_mm,
        larg_mm=caixa.larg_mm,
        alt_mm=caixa.alt_mm,
        tara_g=caixa.tara_g,
    )

    it = iter(itens)
    for iz in range(nz):
        for iy in range(ny):
            for ix in range(nx):
                item = next(it, None)
                if item is None:
                    return volume
                volume.posicoes.append(
                    Posicao(item, ix * dx, iy * dy, iz * dz, dx, dy, dz, rotulo)
                )
    return volume


def pedido_homogeneo(itens: list[Item]) -> bool:
    return len(itens) > 1 and len({i.produto.sku for i in itens}) == 1
