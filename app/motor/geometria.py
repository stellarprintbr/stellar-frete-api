"""
Motor geométrico: decide ONDE cada item fica dentro de uma caixa.

Heurística: guillotine split 3D com escolha best-fit (menor sobra de volume).
Bin packing 3D é NP-difícil — não existe algoritmo que ache o ótimo global
rápido. O que este módulo garante é uma solução VÁLIDA (sem sobreposição, sem
violar regra) e boa o suficiente, em tempo compatível com um checkout.

Este arquivo não conhece nenhum SKU nem nenhuma caixa específica. Ele recebe
retângulos com restrições e devolve coordenadas.
"""
from __future__ import annotations

from typing import Callable, Optional

from .orientacoes import gerar_orientacoes
from .tipos import Caixa, Espaco, Item, Posicao, Volume


class Empacotador:
    """Uma caixa em preenchimento.

    `conflita` é injetado de fora: uma função (sku_a, cat_a, sku_b, cat_b) -> bool
    que responde se dois itens podem dividir a mesma caixa. O motor não carrega
    a tabela de incompatibilidades — ele só pergunta.
    """

    def __init__(self, caixa: Caixa, conflita: Callable[[Item, Item], bool]):
        self.caixa = caixa
        self._conflita = conflita
        self.posicoes: list[Posicao] = []
        self.livres: list[Espaco] = [
            Espaco(0, 0, 0, caixa.comp_util_mm, caixa.larg_util_mm, caixa.alt_util_mm)
        ]
        self.peso_itens_g = 0
        # suportes[i] = índices das posições que sustentam a posição i
        self._suportes: list[list[int]] = []
        # carga_atual[i] = peso já apoiado em cima da posição i
        self._carga_atual: list[int] = []

    # -- consultas -----------------------------------------------------------

    @property
    def vazio(self) -> bool:
        return not self.posicoes

    @property
    def volume_ocupado_mm3(self) -> int:
        return sum(p.dx * p.dy * p.dz for p in self.posicoes)

    def ocupacao(self) -> float:
        vu = self.caixa.volume_util_mm3
        return (self.volume_ocupado_mm3 / vu) if vu else 0.0

    # -- restrições ----------------------------------------------------------

    def _cabe_peso(self, item: Item) -> bool:
        return self.peso_itens_g + item.peso_g <= self.caixa.carga_max_g

    def _compativel(self, item: Item) -> bool:
        return not any(self._conflita(item, p.item) for p in self.posicoes)

    def _suportes_de(self, x: int, y: int, z: int, dx: int, dy: int) -> Optional[list[int]]:
        """Quem sustenta um item colocado nessa posição.

        z == 0 apoia no fundo da caixa: sempre válido, sem suportes.
        z > 0 exige que exista item logo abaixo cobrindo a área XY. Devolve
        None quando a posição é inválida (nada embaixo, ou o que está embaixo
        não aceita peso em cima).
        """
        if z == 0:
            return []

        suportes: list[int] = []
        for i, p in enumerate(self.posicoes):
            if p.z + p.dz != z:
                continue
            sobrepoe_x = not (p.x + p.dx <= x or x + dx <= p.x)
            sobrepoe_y = not (p.y + p.dy <= y or y + dy <= p.y)
            if sobrepoe_x and sobrepoe_y:
                if not p.item.produto.empilhavel:
                    return None
                suportes.append(i)

        return suportes if suportes else None

    def _coluna_abaixo(self, suportes: list[int]) -> list[int]:
        """Toda a coluna sob os suportes diretos, propagando até o fundo.

        Este é o ponto que quase todo bin packing caseiro erra: o item de baixo
        de uma pilha de três aguenta o peso dos DOIS de cima, não só do vizinho
        imediato. Verificar apenas o suporte direto deixa passar coluna que
        amassa o rolo do fundo na prática.
        """
        vistos: set[int] = set()
        pilha = list(suportes)
        while pilha:
            i = pilha.pop()
            if i in vistos:
                continue
            vistos.add(i)
            pilha.extend(self._suportes[i])
        return sorted(vistos)

    def _coluna_aguenta(self, suportes: list[int], peso_g: int) -> Optional[list[int]]:
        coluna = self._coluna_abaixo(suportes)
        for i in coluna:
            prod = self.posicoes[i].item.produto
            if not prod.empilhavel:
                return None
            if self._carga_atual[i] + peso_g > prod.carga_suportada_g:
                return None
        return coluna

    # -- colocação -----------------------------------------------------------

    def tentar_colocar(self, item: Item) -> bool:
        if not self._cabe_peso(item) or not self._compativel(item):
            return False

        melhor = None  # (sobra, chave_determinismo, idx_espaco, orientacao, coluna)

        for idx, esp in enumerate(self.livres):
            for (dx, dy, dz, rotulo) in gerar_orientacoes(item):
                if dx > esp.dx or dy > esp.dy or dz > esp.dz:
                    continue

                suportes = self._suportes_de(esp.x, esp.y, esp.z, dx, dy)
                if suportes is None:
                    continue

                coluna = self._coluna_aguenta(suportes, item.peso_g) if suportes else []
                if suportes and coluna is None:
                    continue

                sobra = esp.volume - (dx * dy * dz)
                # desempate: mais baixo, mais ao fundo, mais à esquerda, rótulo.
                # sem esse critério explícito, empates seriam resolvidos pela
                # ordem de iteração e o resultado variaria entre execuções.
                chave = (esp.z, esp.y, esp.x, rotulo)
                cand = (sobra, chave, idx, (dx, dy, dz, rotulo), suportes, coluna or [])
                if melhor is None or (cand[0], cand[1]) < (melhor[0], melhor[1]):
                    melhor = cand

        if melhor is None:
            return False

        _, _, idx_esp, (dx, dy, dz, rotulo), suportes, coluna = melhor
        esp = self.livres.pop(idx_esp)

        for i in coluna:
            self._carga_atual[i] += item.peso_g

        self.posicoes.append(Posicao(item, esp.x, esp.y, esp.z, dx, dy, dz, rotulo))
        self._suportes.append(list(suportes))
        self._carga_atual.append(0)
        self.peso_itens_g += item.peso_g

        # guillotine split: o espaço restante vira até 3 sub-espaços disjuntos
        for novo in (
            Espaco(esp.x + dx, esp.y, esp.z, esp.dx - dx, esp.dy, esp.dz),  # à direita
            Espaco(esp.x, esp.y + dy, esp.z, dx, esp.dy - dy, esp.dz),      # à frente
            Espaco(esp.x, esp.y, esp.z + dz, dx, dy, esp.dz - dz),          # acima
        ):
            if novo.dx > 0 and novo.dy > 0 and novo.dz > 0:
                self.livres.append(novo)

        # ordem estável da lista de espaços = resultado estável
        self.livres.sort(key=lambda e: (e.z, e.y, e.x, e.dx, e.dy, e.dz))
        return True

    def para_volume(self) -> Volume:
        return Volume(
            caixa=self.caixa,
            posicoes=list(self.posicoes),
            origem="catalogo",
            comp_mm=self.caixa.comp_mm,
            larg_mm=self.caixa.larg_mm,
            alt_mm=self.caixa.alt_mm,
            tara_g=self.caixa.tara_g,
        )


# ---------------------------------------------------------------------------
# Filtro barato — roda ANTES do packing pesado
# ---------------------------------------------------------------------------

def caixa_viavel(itens: list[Item], caixa: Caixa) -> bool:
    """Descarte O(n) de caixas impossíveis.

    Rodar o packing completo em toda caixa do catálogo é caro. Estes três
    testes custam quase nada e eliminam a maioria das candidatas antes disso.
    Nenhum deles PROVA que cabe — eles só provam quando NÃO cabe.
    """
    volume_itens = sum(i.volume_com_folga_mm3 for i in itens)
    if volume_itens > caixa.volume_util_mm3:
        return False

    peso_total = sum(i.peso_g for i in itens)
    if peso_total > caixa.carga_max_g:
        return False

    maior_util = max(caixa.comp_util_mm, caixa.larg_util_mm, caixa.alt_util_mm)
    for item in itens:
        orientacoes = gerar_orientacoes(item)
        # existe alguma orientação que caiba nos três eixos ao mesmo tempo?
        if not any(
            dx <= caixa.comp_util_mm and dy <= caixa.larg_util_mm and dz <= caixa.alt_util_mm
            for (dx, dy, dz, _) in orientacoes
        ):
            return False
        if min(max(o[0], o[1], o[2]) for o in orientacoes) > maior_util:
            return False

    return True
