"""Motor de embalagem — geometria + custo, sem dependência de banco ou HTTP."""
from .seletor import resolver, construir_conflito
from .tipos import Caixa, Item, Produto, Solucao, Transportadora, Volume

__all__ = ["resolver", "construir_conflito", "Caixa", "Item", "Produto",
           "Solucao", "Transportadora", "Volume"]
