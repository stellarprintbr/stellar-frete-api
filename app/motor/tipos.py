"""
Tipos do motor de embalagem.

REGRA DE OURO DESTE MÓDULO: nada aqui usa float.
Medidas em milímetros inteiros, pesos em gramas inteiras, dinheiro em centavos.
Ponto flutuante mente sobre encaixe (10.1+10.1+10.1 > 30.3 pro computador) e o
erro aparece como "não coube" numa caixa onde caberia — sem exceção, sem log.
A conversão pra cm/kg/reais acontece só na borda da API.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Catálogo
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Caixa:
    id: int
    codigo: str
    nome: str
    # externas: o que a transportadora mede e cobra
    comp_mm: int
    larg_mm: int
    alt_mm: int
    # úteis: o vão interno real, o que de fato cabe
    comp_util_mm: int
    larg_util_mm: int
    alt_util_mm: int
    tara_g: int
    carga_max_g: int
    custo_centavos: int
    prioridade: int = 0

    @property
    def volume_externo_mm3(self) -> int:
        return self.comp_mm * self.larg_mm * self.alt_mm

    @property
    def volume_util_mm3(self) -> int:
        return self.comp_util_mm * self.larg_util_mm * self.alt_util_mm

    @property
    def dims_ordenadas_mm(self) -> tuple[int, int, int]:
        """Maior, média, menor. É assim que a transportadora avalia os limites:
        a caixa pode ser virada no balcão, então o rótulo do campo não importa."""
        d = sorted((self.comp_mm, self.larg_mm, self.alt_mm), reverse=True)
        return (d[0], d[1], d[2])


@dataclass(frozen=True)
class Produto:
    sku: str
    nome: str
    comp_mm: int
    larg_mm: int
    alt_mm: int
    peso_g: int
    categoria: str
    orientacao: str            # livre | em_pe | deitado | travada
    eixo_vertical: str         # C | L | A  -> qual medida é a vertical física
    empilhavel: bool
    carga_suportada_g: int
    fragil: bool
    modo_embalagem: str        # catalogo | caixa_fixa | sem_caixa
    caixa_fixa_id: Optional[int]
    caixa_fixa_consolida: bool
    folga_mm: int

    @property
    def volume_mm3(self) -> int:
        return self.comp_mm * self.larg_mm * self.alt_mm


@dataclass(frozen=True)
class Transportadora:
    id: int
    codigo: str
    nome: str
    metodo_cubagem: str              # divisor_cm3 | fator_m3
    divisor_cm3: Optional[int]
    fator_m3_g: Optional[int]
    max_soma_dimensoes_mm: Optional[int]
    min_soma_dimensoes_mm: Optional[int]
    max_lado_mm: Optional[int]
    min_maior_lado_mm: Optional[int]
    min_lado_medio_mm: Optional[int]
    min_menor_lado_mm: Optional[int]
    peso_max_volume_g: Optional[int]
    limiar_taxa_extra_mm: Optional[int]
    taxa_extra_centavos: int
    tarifa_kg_centavos: int
    custo_fixo_volume_centavos: int


# ---------------------------------------------------------------------------
# Instâncias de item (uma unidade física a posicionar)
# ---------------------------------------------------------------------------

@dataclass
class Item:
    """Uma unidade física. Pedido com qty=3 de um SKU vira 3 Item.

    `seq` é um número estável usado como último critério de desempate em toda
    ordenação do motor. Sem ele, iterar sobre estruturas com ordem indefinida
    faria o mesmo pedido devolver caixas diferentes entre execuções — e aí não
    tem como o suporte reproduzir a reclamação do cliente.
    """
    produto: Produto
    seq: int

    @property
    def dims_brutas_mm(self) -> tuple[int, int, int]:
        return (self.produto.comp_mm, self.produto.larg_mm, self.produto.alt_mm)

    @property
    def dims_com_folga_mm(self) -> tuple[int, int, int]:
        """Dimensões + folga de embalagem nos DOIS lados de cada eixo.
        Sem isso, um rolo de 320mm "cabe" num vão de 320mm — no papel. Na
        bancada falta o plástico bolha e a aba da caixa não fecha."""
        f = 2 * self.produto.folga_mm
        return (self.produto.comp_mm + f,
                self.produto.larg_mm + f,
                self.produto.alt_mm + f)

    @property
    def peso_g(self) -> int:
        return self.produto.peso_g

    @property
    def volume_com_folga_mm3(self) -> int:
        c, l, a = self.dims_com_folga_mm
        return c * l * a


@dataclass
class Posicao:
    """Onde um item ficou dentro da caixa. Origem (0,0,0) no canto inferior
    esquerdo do fundo. Eixos: X = comprimento, Y = largura, Z = altura."""
    item: Item
    x: int
    y: int
    z: int
    dx: int
    dy: int
    dz: int
    orientacao: str   # rótulo legível, ex.: "CLA", "LCA"


@dataclass
class Espaco:
    """Vão livre dentro da caixa, ainda não ocupado."""
    x: int
    y: int
    z: int
    dx: int
    dy: int
    dz: int

    @property
    def volume(self) -> int:
        return self.dx * self.dy * self.dz


# ---------------------------------------------------------------------------
# Resultado
# ---------------------------------------------------------------------------

@dataclass
class Volume:
    """Um pacote fechado, pronto pra postar."""
    caixa: Optional[Caixa]        # None quando o produto vai sem caixa
    posicoes: list[Posicao] = field(default_factory=list)
    origem: str = "catalogo"      # catalogo | caixa_fixa | sem_caixa
    # dimensões externas efetivas (da caixa, ou do próprio produto se sem_caixa)
    comp_mm: int = 0
    larg_mm: int = 0
    alt_mm: int = 0
    tara_g: int = 0

    @property
    def peso_itens_g(self) -> int:
        return sum(p.item.peso_g for p in self.posicoes)

    @property
    def peso_real_g(self) -> int:
        return self.peso_itens_g + self.tara_g

    @property
    def volume_externo_mm3(self) -> int:
        return self.comp_mm * self.larg_mm * self.alt_mm

    @property
    def volume_ocupado_mm3(self) -> int:
        return sum(p.dx * p.dy * p.dz for p in self.posicoes)

    @property
    def dims_ordenadas_mm(self) -> tuple[int, int, int]:
        d = sorted((self.comp_mm, self.larg_mm, self.alt_mm), reverse=True)
        return (d[0], d[1], d[2])


@dataclass
class Solucao:
    volumes: list[Volume] = field(default_factory=list)
    estrategia: str = ""
    custo_centavos: int = 0
    peso_real_total_g: int = 0
    peso_taxavel_total_g: int = 0

    @property
    def chave_ordenacao(self) -> tuple:
        """Desempate 100% determinístico, na ordem que importa pro negócio:
        custo → menos volumes → menor volume total → códigos das caixas.
        O último critério existe só pra garantir que empates absolutos sempre
        resolvam do mesmo jeito, execução após execução."""
        return (
            self.custo_centavos,
            len(self.volumes),
            sum(v.volume_externo_mm3 for v in self.volumes),
            tuple(sorted((v.caixa.codigo if v.caixa else "~SEM_CAIXA") for v in self.volumes)),
        )
