"""
Orquestrador: gera várias soluções possíveis e escolhe a mais barata.

A diferença entre este módulo e um bin packing ingênuo está numa linha só:
um motor ingênuo para na PRIMEIRA caixa que couber tudo. Este gera vários
candidatos completos — caixa única testando todas as caixas, multi-caixa em
três ordenações diferentes, atalho de lote — calcula o custo real de cada um
e só então decide.

"Cabe" nunca foi o critério. "Custa menos" é.
"""
from __future__ import annotations

import time
from typing import Callable, Iterable, Optional

from . import custo as mod_custo
from .geometria import Empacotador, caixa_viavel
from .lote import capacidade_por_caixa, montar_volume_lote, pedido_homogeneo
from .tipos import Caixa, Item, Produto, Solucao, Transportadora, Volume


class Relogio:
    """Orçamento de tempo. Bin packing 3D é NP-difícil: sem teto de tempo, um
    pedido patológico roda por minutos e derruba o checkout. Com teto, o motor
    devolve o melhor que achou até ali — sempre uma resposta válida."""

    def __init__(self, limite_ms: int):
        self.inicio = time.monotonic()
        self.limite_s = max(limite_ms, 1) / 1000.0
        self.estourou = False

    def acabou(self) -> bool:
        if time.monotonic() - self.inicio > self.limite_s:
            self.estourou = True
            return True
        return False

    def decorrido_ms(self) -> int:
        return int((time.monotonic() - self.inicio) * 1000)


# ---------------------------------------------------------------------------
# Incompatibilidade
# ---------------------------------------------------------------------------

def construir_conflito(pares: Iterable[tuple[str, str]]) -> Callable[[Item, Item], bool]:
    """Recebe pares normalizados ('categoria:tinta', 'categoria:poliamida') e
    devolve a função que o motor consulta.

    Vale nos dois sentidos, e cruza SKU com categoria: uma regra declarada por
    categoria também barra o SKU que pertence a ela.
    """
    conjunto = set()
    for a, b in pares:
        conjunto.add((a, b))
        conjunto.add((b, a))

    def conflita(x: Item, y: Item) -> bool:
        chaves_x = (f"sku:{x.produto.sku}", f"categoria:{x.produto.categoria}")
        chaves_y = (f"sku:{y.produto.sku}", f"categoria:{y.produto.categoria}")
        return any((cx, cy) in conjunto for cx in chaves_x for cy in chaves_y)

    return conflita


def existe_conflito(itens: list[Item], conflita) -> bool:
    for i in range(len(itens)):
        for j in range(i + 1, len(itens)):
            if conflita(itens[i], itens[j]):
                return True
    return False


def particionar(itens: list[Item], conflita) -> list[list[Item]]:
    """Separa os itens em grupos que PODEM dividir caixa.

    Sem isso, um pedido com tinta e poliamida perdia o candidato "caixa única"
    inteiro: como o pedido tem conflito, o motor pulava direto pro multi-caixa
    guloso, que abre a menor caixa que aceita cada item e nunca reconsidera.
    Resultado observado em teste: duas tintas iam em duas caixas pequenas
    (R$ 86,04) quando as duas caberiam numa CX-03 (R$ 69,13).

    Particionando primeiro, cada grupo compatível volta a receber a busca
    completa — inclusive o teste de todas as caixas do catálogo.

    A coloração é gulosa (Welsh-Powell: maior grau primeiro). Colorir grafo com
    o número mínimo de cores é NP-difícil, mas conflitos reais de e-commerce são
    poucos e esparsos, então o guloso acerta na prática.
    """
    por_sku: dict[str, list[Item]] = {}
    for item in itens:
        por_sku.setdefault(item.produto.sku, []).append(item)

    skus = sorted(por_sku)
    if len(skus) <= 1:
        return [itens]

    adj: dict[str, set[str]] = {s: set() for s in skus}
    for a in range(len(skus)):
        for b in range(a + 1, len(skus)):
            if conflita(por_sku[skus[a]][0], por_sku[skus[b]][0]):
                adj[skus[a]].add(skus[b])
                adj[skus[b]].add(skus[a])

    if not any(adj.values()):
        return [itens]

    ordem = sorted(skus, key=lambda s: (-len(adj[s]), s))
    cor: dict[str, int] = {}
    for sku in ordem:
        usadas = {cor[v] for v in adj[sku] if v in cor}
        c = 0
        while c in usadas:
            c += 1
        cor[sku] = c

    grupos: dict[int, list[Item]] = {}
    for sku in skus:
        grupos.setdefault(cor[sku], []).extend(por_sku[sku])

    return [grupos[c] for c in sorted(grupos)]


# ---------------------------------------------------------------------------
# Ordenações (a heurística gulosa é sensível à ordem; por isso testamos várias)
# ---------------------------------------------------------------------------

_ORDENACOES: dict[str, Callable[[Item], tuple]] = {
    # maior volume primeiro: o clássico First Fit Decreasing
    "volume": lambda i: (-i.volume_com_folga_mm3, i.produto.sku, i.seq),
    # maior aresta primeiro: prioriza quem tem gargalo de dimensão
    "aresta": lambda i: (-max(i.dims_com_folga_mm), -i.volume_com_folga_mm3, i.produto.sku, i.seq),
    # mais pesado primeiro: tende a montar pilhas estáveis (pesado embaixo)
    "peso": lambda i: (-i.peso_g, -i.volume_com_folga_mm3, i.produto.sku, i.seq),
}


# ---------------------------------------------------------------------------
# Geração de candidatos
# ---------------------------------------------------------------------------

def _candidato_caixa_unica(
    itens: list[Item], caixas: list[Caixa], conflita, relogio: Relogio
) -> list[Solucao]:
    """Testa TODAS as caixas viáveis, não só a primeira que serve.

    Parar na primeira é o erro que faz o pedido ir numa caixa desnecessariamente
    grande: a menor caixa que comporta tudo nem sempre é a mais barata quando a
    conta inclui cubagem.
    """
    solucoes: list[Solucao] = []
    ordenados = sorted(itens, key=_ORDENACOES["volume"])

    for caixa in caixas:
        if relogio.acabou():
            break
        if not caixa_viavel(itens, caixa):
            continue

        emp = Empacotador(caixa, conflita)
        if all(emp.tentar_colocar(i) for i in ordenados):
            solucoes.append(Solucao(volumes=[emp.para_volume()], estrategia=f"unica:{caixa.codigo}"))

    return solucoes


def _candidato_multi(
    itens: list[Item], caixas: list[Caixa], conflita, relogio: Relogio, ordem: str
) -> Optional[Solucao]:
    """First Fit Decreasing multi-caixa.

    Cada item tenta entrar nas caixas já abertas; se não couber em nenhuma,
    abre a menor caixa capaz de recebê-lo. A caixa nova é escolhida pelo menor
    volume que aceita o item — a comparação de custo entre estratégias inteiras
    acontece depois, no seletor.
    """
    abertos: list[Empacotador] = []
    ordenados = sorted(itens, key=_ORDENACOES[ordem])

    for item in ordenados:
        if relogio.acabou():
            return None

        if any(emp.tentar_colocar(item) for emp in abertos):
            continue

        aberto_novo = False
        for caixa in caixas:
            if not caixa_viavel([item], caixa):
                continue
            emp = Empacotador(caixa, conflita)
            if emp.tentar_colocar(item):
                abertos.append(emp)
                aberto_novo = True
                break

        if not aberto_novo:
            # nem sozinho o item cabe em qualquer caixa do catálogo
            return None

    return Solucao(volumes=[e.para_volume() for e in abertos], estrategia=f"multi:{ordem}")


def _candidato_lote(
    itens: list[Item], caixas: list[Caixa], relogio: Relogio
) -> list[Solucao]:
    """Atalho para pedido de N unidades idênticas: resolve por aritmética.

    Sem isso, 200 unidades do mesmo item viram 200 buscas de posição e a API
    estoura o tempo. Com isso, o pior caso vira o mais rápido.
    """
    if not pedido_homogeneo(itens):
        return []

    solucoes: list[Solucao] = []
    modelo = itens[0]
    total = len(itens)

    for caixa in caixas:
        if relogio.acabou():
            break
        cap, arranjo = capacidade_por_caixa(caixa, modelo)
        if cap <= 0:
            continue

        volumes: list[Volume] = []
        restantes = list(itens)
        while restantes:
            fatia, restantes = restantes[:cap], restantes[cap:]
            volumes.append(montar_volume_lote(caixa, fatia, arranjo))

        solucoes.append(
            Solucao(volumes=volumes, estrategia=f"lote:{caixa.codigo}x{len(volumes)}")
        )

    return solucoes


def _resolver_grupo(
    itens: list[Item], caixas: list[Caixa], conflita, transp: Transportadora, relogio: Relogio
) -> Optional[tuple[Solucao, int]]:
    """Melhor solução para um grupo de itens que podem dividir caixa.

    Devolve (solução, quantidade de candidatos avaliados) ou None se o grupo
    não couber em lugar nenhum.
    """
    candidatos: list[Solucao] = []

    # Pedido homogêneo: o arranjo em grade já é o melhor uso do espaço para
    # itens idênticos, e é O(1) por caixa. Rodar a busca posicional em cima
    # disso só queima o orçamento de tempo — foi o que estourou o relógio num
    # teste com 150 unidades, deixando a resposta marcada como "parcial" sem
    # necessidade nenhuma.
    if pedido_homogeneo(itens):
        candidatos = _candidato_lote(itens, caixas, relogio)
        if candidatos:
            for s in candidatos:
                mod_custo.avaliar(s, transp)
            return min(candidatos, key=lambda s: s.chave_ordenacao), len(candidatos)

    candidatos.extend(_candidato_caixa_unica(itens, caixas, conflita, relogio))

    for ordem in ("volume", "aresta", "peso"):
        if relogio.acabou():
            break
        s = _candidato_multi(itens, caixas, conflita, relogio, ordem)
        if s is not None:
            candidatos.append(s)

    if not candidatos:
        return None

    for s in candidatos:
        mod_custo.avaliar(s, transp)
    return min(candidatos, key=lambda s: s.chave_ordenacao), len(candidatos)


# ---------------------------------------------------------------------------
# Triagem de exceções
# ---------------------------------------------------------------------------

def _volume_sem_caixa(item: Item) -> Volume:
    """Produto que viaja sozinho: ele mesmo é o volume. A folga entra nas
    dimensões porque mesmo sem caixa vai filme/canto de proteção em volta."""
    c, l, a = item.dims_com_folga_mm
    v = Volume(caixa=None, origem="sem_caixa", comp_mm=c, larg_mm=l, alt_mm=a, tara_g=0)
    from .tipos import Posicao
    v.posicoes.append(Posicao(item, 0, 0, 0, c, l, a, "CLA"))
    return v


def _volumes_caixa_fixa(
    itens: list[Item], caixas_por_id: dict[int, Caixa], conflita
) -> tuple[list[Volume], list[str]]:
    """Produtos com caixa obrigatória saem da otimização.

    `caixa_fixa_consolida` resolve a ambiguidade que sempre aparece: 5 tintas
    com caixa fixa são 5 caixas ou 1 caixa com as 5 dentro? Ligado, enche a
    caixa. Desligado, é uma por unidade (produto que já vem embalado de fábrica).
    """
    volumes: list[Volume] = []
    alertas: list[str] = []

    grupos: dict[tuple[int, bool], list[Item]] = {}
    for item in itens:
        chave = (item.produto.caixa_fixa_id, item.produto.caixa_fixa_consolida)
        grupos.setdefault(chave, []).append(item)

    for (caixa_id, consolida), grupo in sorted(grupos.items(), key=lambda kv: (kv[0][0] or 0, kv[0][1])):
        caixa = caixas_por_id.get(caixa_id)
        if caixa is None:
            alertas.append(
                f"Caixa fixa id={caixa_id} não encontrada ou inativa; "
                f"itens {[i.produto.sku for i in grupo]} ficaram de fora."
            )
            continue

        if not consolida:
            for item in grupo:
                emp = Empacotador(caixa, conflita)
                if emp.tentar_colocar(item):
                    v = emp.para_volume()
                    v.origem = "caixa_fixa"
                    volumes.append(v)
                else:
                    alertas.append(
                        f"{item.produto.sku} não cabe na caixa fixa {caixa.codigo}. "
                        f"Revise a regra ou as dimensões."
                    )
            continue

        restantes = sorted(grupo, key=_ORDENACOES["volume"])
        while restantes:
            emp = Empacotador(caixa, conflita)
            sobrou: list[Item] = []
            for item in restantes:
                if not emp.tentar_colocar(item):
                    sobrou.append(item)
            if emp.vazio:
                alertas.append(
                    f"Nenhum item do grupo cabe na caixa fixa {caixa.codigo}: "
                    f"{[i.produto.sku for i in sobrou]}"
                )
                break
            v = emp.para_volume()
            v.origem = "caixa_fixa"
            volumes.append(v)
            restantes = sobrou

    return volumes, alertas


# ---------------------------------------------------------------------------
# Ponto de entrada do motor
# ---------------------------------------------------------------------------

def resolver(
    itens: list[Item],
    caixas: list[Caixa],
    transp: Transportadora,
    pares_incompativeis: Iterable[tuple[str, str]] = (),
    tempo_max_ms: int = 800,
) -> dict:
    """Resolve o pedido inteiro. Devolve dict com solução, alertas e diagnóstico."""
    relogio = Relogio(tempo_max_ms)
    conflita = construir_conflito(pares_incompativeis)
    alertas: list[dict] = []

    # -- filtro de caixas aceitas pela transportadora -----------------------
    caixas_ok = [c for c in caixas if mod_custo.caixa_aceita_por_transportadora(c, transp)]
    for c in caixas:
        if c not in caixas_ok:
            alertas.append({
                "codigo": "CAIXA_FORA_DO_LIMITE",
                "mensagem": f"Caixa {c.codigo} não atende aos limites de {transp.nome} "
                            f"e foi ignorada neste cálculo.",
            })
    # ordem determinística: menor volume primeiro, prioridade manual desempata
    caixas_ok.sort(key=lambda c: (c.volume_externo_mm3, -c.prioridade, c.id))
    caixas_por_id = {c.id: c for c in caixas_ok}

    # -- triagem ------------------------------------------------------------
    pool: list[Item] = []
    fixos: list[Item] = []
    volumes_extra: list[Volume] = []

    for item in itens:
        modo = item.produto.modo_embalagem
        if modo == "sem_caixa":
            volumes_extra.append(_volume_sem_caixa(item))
        elif modo == "caixa_fixa":
            fixos.append(item)
        else:
            pool.append(item)

    if fixos:
        vols, alertas_fixos = _volumes_caixa_fixa(fixos, caixas_por_id, conflita)
        volumes_extra.extend(vols)
        alertas.extend({"codigo": "CAIXA_FIXA", "mensagem": m} for m in alertas_fixos)

    if not caixas_ok and pool:
        return {
            "solucao": None,
            "alertas": alertas + [{
                "codigo": "SEM_CAIXA_DISPONIVEL",
                "mensagem": f"Nenhuma caixa do catálogo atende aos limites de {transp.nome}.",
            }],
            "diagnostico": {"candidatos": 0, "tempo_ms": relogio.decorrido_ms()},
        }

    # -- geração de candidatos, por grupo compatível ------------------------
    volumes_pool: list[Volume] = []
    estrategias: list[str] = []
    total_candidatos = 0

    if pool:
        for grupo in particionar(pool, conflita):
            melhor = _resolver_grupo(grupo, caixas_ok, conflita, transp, relogio)
            if melhor is None:
                return {
                    "solucao": None,
                    "alertas": alertas + [{
                        "codigo": "NAO_EMPACOTAVEL",
                        "mensagem": "Não foi possível montar nenhuma combinação válida com as "
                                    "caixas ativas. Verifique dimensões, folga de embalagem ou "
                                    "cadastre uma caixa maior.",
                    }],
                    "diagnostico": {"candidatos": total_candidatos,
                                    "tempo_ms": relogio.decorrido_ms()},
                }
            solucao_grupo, n_cand = melhor
            volumes_pool.extend(solucao_grupo.volumes)
            estrategias.append(solucao_grupo.estrategia)
            total_candidatos += n_cand

    vencedora = Solucao(
        volumes=volumes_pool + volumes_extra,
        estrategia=" + ".join(estrategias) if estrategias else "somente_excecoes",
    )
    mod_custo.avaliar(vencedora, transp)

    # -- validação final dos limites por volume -----------------------------
    for v in vencedora.volumes:
        for problema in mod_custo.violacoes_transportadora(v, transp):
            alertas.append({
                "codigo": "LIMITE_TRANSPORTADORA",
                "mensagem": f"Volume {(v.caixa.codigo if v.caixa else 'sem caixa')}: {problema}",
            })

    if relogio.estourou:
        alertas.append({
            "codigo": "TEMPO_ESGOTADO",
            "mensagem": "O orçamento de tempo acabou antes de testar todas as combinações. "
                        "O resultado é válido, mas pode não ser o mais barato possível.",
        })

    return {
        "solucao": vencedora,
        "alertas": alertas,
        "diagnostico": {
            "candidatos": total_candidatos,
            "estrategia": vencedora.estrategia,
            "tempo_ms": relogio.decorrido_ms(),
            "tempo_esgotado": relogio.estourou,
        },
    }
