"""
Modelo de custo — é aqui que se decide o que é "melhor".

O motor geométrico só sabe dizer se cabe. Quem escolhe entre "uma caixa grande"
e "três caixas pequenas" é esta função de custo, e ela é a parte mais fácil de
errar do sistema inteiro.

O ERRO QUE PARECE CERTO
-----------------------
A intuição diz: minimize o peso cubado total. Mas peso cubado é calculado a
partir do TAMANHO DA CAIXA, não do conteúdo. Duas caixas menores quase sempre
somam menos volume que uma caixa maior — a caixa maior carrega o próprio ar
como custo. Levando ao extremo, a solução "ótima" de um otimizador que só
minimiza cubagem é: uma caixinha por produto.

Matematicamente correto. Operacionalmente absurdo.

O que falta no modelo é o custo real de despachar um volume a mais: frete
mínimo por pacote, taxa de coleta, e a mão de obra de montar e lacrar. Esse é o
papel de `custo_fixo_volume_centavos`. Sem esse campo preenchido com um valor
realista, este motor vai picotar todos os pedidos em caixinhas — e o número não
tem como sair de dentro do código, ele é do seu contrato com a transportadora.
"""
from __future__ import annotations

from .tipos import Solucao, Transportadora, Volume


# ---------------------------------------------------------------------------
# Cubagem
# ---------------------------------------------------------------------------

def peso_cubado_g(volume: Volume, transp: Transportadora) -> int:
    """Peso cubado em gramas, no método da transportadora.

    Não existe "a fórmula da cubagem". 6000 é a convenção de Correios/aéreo
    sobre cm³. Rodoviária costuma cobrar por m³ com fator próprio (ex.: 300
    kg/m³). Usar o divisor errado faz o motor otimizar para uma conta que
    aquela transportadora não usa — e escolher a caixa errada com convicção.
    """
    volume_mm3 = volume.volume_externo_mm3

    if transp.metodo_cubagem == "fator_m3":
        # mm³ -> m³ é 1e9; multiplicado pelo fator em g/m³
        return (volume_mm3 * (transp.fator_m3_g or 0)) // 1_000_000_000

    # divisor_cm3 (padrão): volume em cm³ dividido pelo divisor, resultado em kg
    divisor = transp.divisor_cm3 or 6000
    volume_cm3 = volume_mm3 // 1000
    return (volume_cm3 * 1000) // divisor


def peso_taxavel_g(volume: Volume, transp: Transportadora) -> int:
    """A transportadora cobra pelo MAIOR entre peso real e peso cubado."""
    return max(volume.peso_real_g, peso_cubado_g(volume, transp))


# ---------------------------------------------------------------------------
# Limites de postagem
# ---------------------------------------------------------------------------

def violacoes_transportadora(volume: Volume, transp: Transportadora) -> list[str]:
    """Motivos pelos quais este volume seria recusado na postagem.

    Uma caixa pode ser geometricamente perfeita e inaceitável no balcão. Sem
    esta checagem o motor entrega com confiança uma solução que a transportadora
    não aceita, e o problema só aparece na hora de despachar.

    Os mínimos são comparados contra as dimensões ORDENADAS (maior, média,
    menor), não contra os campos comprimento/largura/altura como cadastrados:
    a caixa pode ser virada no balcão, então o rótulo do campo não vale nada.
    Modelar isso como um "lado mínimo" único rejeita indevidamente caixas altas
    e estreitas, que são justamente as melhores para frascos em pé.
    """
    problemas: list[str] = []
    maior, medio, menor = volume.dims_ordenadas_mm
    soma = volume.comp_mm + volume.larg_mm + volume.alt_mm

    if transp.max_soma_dimensoes_mm and soma > transp.max_soma_dimensoes_mm:
        problemas.append(
            f"soma das dimensões {soma/10:.1f}cm excede o máximo de "
            f"{transp.max_soma_dimensoes_mm/10:.1f}cm"
        )
    if transp.min_soma_dimensoes_mm and soma < transp.min_soma_dimensoes_mm:
        problemas.append(
            f"soma das dimensões {soma/10:.1f}cm abaixo do mínimo de "
            f"{transp.min_soma_dimensoes_mm/10:.1f}cm"
        )
    if transp.max_lado_mm and maior > transp.max_lado_mm:
        problemas.append(
            f"maior lado {maior/10:.1f}cm excede o máximo de {transp.max_lado_mm/10:.1f}cm"
        )
    if transp.min_maior_lado_mm and maior < transp.min_maior_lado_mm:
        problemas.append(f"maior lado abaixo do mínimo de {transp.min_maior_lado_mm/10:.1f}cm")
    if transp.min_lado_medio_mm and medio < transp.min_lado_medio_mm:
        problemas.append(f"lado médio abaixo do mínimo de {transp.min_lado_medio_mm/10:.1f}cm")
    if transp.min_menor_lado_mm and menor < transp.min_menor_lado_mm:
        problemas.append(f"menor lado abaixo do mínimo de {transp.min_menor_lado_mm/10:.1f}cm")
    if transp.peso_max_volume_g and volume.peso_real_g > transp.peso_max_volume_g:
        problemas.append(
            f"peso {volume.peso_real_g/1000:.2f}kg excede o máximo de "
            f"{transp.peso_max_volume_g/1000:.2f}kg por volume"
        )

    return problemas


def caixa_aceita_por_transportadora(caixa, transp: Transportadora) -> bool:
    """Mesmo teste de limites, mas aplicado à caixa vazia — usado como filtro
    antes de gastar tempo empacotando nela."""
    d = sorted((caixa.comp_mm, caixa.larg_mm, caixa.alt_mm), reverse=True)
    soma = sum(d)
    if transp.max_soma_dimensoes_mm and soma > transp.max_soma_dimensoes_mm:
        return False
    if transp.min_soma_dimensoes_mm and soma < transp.min_soma_dimensoes_mm:
        return False
    if transp.max_lado_mm and d[0] > transp.max_lado_mm:
        return False
    if transp.min_maior_lado_mm and d[0] < transp.min_maior_lado_mm:
        return False
    if transp.min_lado_medio_mm and d[1] < transp.min_lado_medio_mm:
        return False
    if transp.min_menor_lado_mm and d[2] < transp.min_menor_lado_mm:
        return False
    return True


# ---------------------------------------------------------------------------
# Custo
# ---------------------------------------------------------------------------

def custo_volume_centavos(volume: Volume, transp: Transportadora) -> int:
    taxavel = peso_taxavel_g(volume, transp)

    custo = (taxavel * transp.tarifa_kg_centavos) // 1000       # frete
    custo += volume.caixa.custo_centavos if volume.caixa else 0  # a caixa em si
    custo += transp.custo_fixo_volume_centavos                   # <- o freio

    # sobretaxa por dimensão: algumas transportadoras cobram extra quando um
    # lado passa de certo limite, mesmo dentro do máximo permitido. Sem isso o
    # motor acha que uma caixa comprida sai barato.
    if transp.limiar_taxa_extra_mm and transp.taxa_extra_centavos:
        if max(volume.comp_mm, volume.larg_mm, volume.alt_mm) > transp.limiar_taxa_extra_mm:
            custo += transp.taxa_extra_centavos

    return custo


def avaliar(solucao: Solucao, transp: Transportadora) -> Solucao:
    """Preenche custo e pesos totais da solução. Idempotente."""
    solucao.custo_centavos = sum(custo_volume_centavos(v, transp) for v in solucao.volumes)
    solucao.peso_real_total_g = sum(v.peso_real_g for v in solucao.volumes)
    solucao.peso_taxavel_total_g = sum(peso_taxavel_g(v, transp) for v in solucao.volumes)
    return solucao
