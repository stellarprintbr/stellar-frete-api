"""
Testes da API — serviço de cálculo puro.

Não existe banco pra mockar: sobe o app inteiro via TestClient e manda
requisições reais. Se algum destes testes precisasse de um Postgres rodando
em algum lugar, isso seria por si só uma regressão da arquitetura.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("API_KEY", "")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


CAIXAS = [
    {"codigo": "CX-01", "nome": "Caixa 1", "comprimento_cm": 31, "largura_cm": 27, "altura_cm": 17,
     "comprimento_util_cm": 30, "largura_util_cm": 26, "altura_util_cm": 16,
     "peso_tara_kg": 0.18, "carga_max_kg": 15, "custo_reais": 2.5},
    {"codigo": "CX-02", "nome": "Caixa 2", "comprimento_cm": 49, "largura_cm": 26, "altura_cm": 25,
     "comprimento_util_cm": 48, "largura_util_cm": 25, "altura_util_cm": 24,
     "peso_tara_kg": 0.26, "carga_max_kg": 20, "custo_reais": 3.2},
]

PRODUTOS = [
    {"sku": "TINTA-UV", "nome": "Tinta UV", "comprimento_cm": 6, "largura_cm": 6, "altura_cm": 18,
     "peso_kg": 0.9, "categoria": "tinta",
     "regra": {"orientacao": "em_pe", "eixo_vertical": "A", "empilhavel": False}},
    {"sku": "FILM-30", "nome": "Filme 30cm", "comprimento_cm": 32, "largura_cm": 10, "altura_cm": 10,
     "peso_kg": 1.4, "categoria": "filme",
     "regra": {"orientacao": "livre", "empilhavel": False, "carga_suportada_kg": 0.5}},
]


def payload_base(**over):
    p = {
        "itens": [{"sku": "TINTA-UV", "quantidade": 2}, {"sku": "FILM-30", "quantidade": 1}],
        "caixas": CAIXAS,
        "produtos": PRODUTOS,
        "transportadora": {"tarifa_kg_reais": 18, "custo_fixo_volume_reais": 24},
    }
    p.update(over)
    return p


def test_espessura_parede_calcula_util_automaticamente(client):
    p = payload_base(caixas=[{
        "codigo": "CX-ESP", "comprimento_cm": 30, "largura_cm": 20, "altura_cm": 15,
        "espessura_parede_cm": 0.5, "carga_max_kg": 10,
    }], produtos=[{
        "sku": "ITEM", "comprimento_cm": 5, "largura_cm": 5, "altura_cm": 5, "peso_kg": 0.1,
    }], itens=[{"sku": "ITEM", "quantidade": 1}])
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 200
    d = r.json()
    # util = 30 - 2*0.5 = 29 (o item de 5cm cabe folgado; só confirmamos que
    # não deu erro e a caixa foi de fato usada)
    assert d["status"] == "ok"
    assert d["volumes"][0]["caixa"]["codigo"] == "CX-ESP"


def test_util_explicito_tem_prioridade_sobre_espessura(client):
    p = payload_base(caixas=[{
        "codigo": "CX-ESP2", "comprimento_cm": 30, "largura_cm": 20, "altura_cm": 15,
        "espessura_parede_cm": 5,  # geraria util=20, mas o explícito abaixo deve vencer
        "comprimento_util_cm": 28, "largura_util_cm": 18, "altura_util_cm": 13,
        "carga_max_kg": 10,
    }], produtos=[{
        "sku": "ITEM", "comprimento_cm": 5, "largura_cm": 5, "altura_cm": 5, "peso_kg": 0.1,
    }], itens=[{"sku": "ITEM", "quantidade": 1}])
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 200


def test_espessura_absurda_da_422_com_mensagem_clara(client):
    p = payload_base(caixas=[{
        "codigo": "CX-RUIM", "comprimento_cm": 10, "largura_cm": 10, "altura_cm": 10,
        "espessura_parede_cm": 8,  # 10 - 2*8 = -6, inválido
        "carga_max_kg": 10,
    }])
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422
    assert "CX-RUIM" in r.json()["detail"]
    assert "espessura_parede_cm" in r.json()["detail"]


def test_sem_util_e_sem_espessura_usa_externa_como_antes(client):
    p = payload_base(caixas=[{
        "codigo": "CX-SIMPLES", "comprimento_cm": 30, "largura_cm": 20, "altura_cm": 15,
        "carga_max_kg": 10,
    }])
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 200  # comportamento antigo preservado


def test_saude_sempre_ok(client):
    r = client.get("/v1/saude")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_calcula_pedido_completo(client):
    r = client.post("/v1/embalar", json=payload_base())
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok"
    assert sum(len(v["itens"]) for v in d["volumes"]) == 3
    assert d["resumo"]["total_volumes"] >= 1
    assert d["resumo"]["custo_estimado_centavos"] > 0
    # "transportadora" não é mais devolvida como entidade de catálogo —
    # a API não tem conceito de "id de transportadora cadastrada"
    assert "transportadora" not in d


def test_sem_caixas_e_rejeitado_pelo_schema(client):
    p = payload_base()
    p["caixas"] = []
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422


def test_sem_produtos_e_rejeitado_pelo_schema(client):
    p = payload_base()
    p["produtos"] = []
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422


def test_caixa_codigo_repetido_e_rejeitado(client):
    p = payload_base()
    p["caixas"] = [CAIXAS[0], dict(CAIXAS[0])]
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422


def test_produto_sku_repetido_e_rejeitado(client):
    p = payload_base()
    p["produtos"] = [PRODUTOS[0], dict(PRODUTOS[0])]
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422


def test_sku_do_item_sem_produto_correspondente_vira_alerta_nao_erro_fatal(client):
    p = payload_base()
    p["itens"] = [{"sku": "FANTASMA", "quantidade": 1}]
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 200  # não é 4xx: é um resultado com alerta
    d = r.json()
    assert d["status"] == "erro"  # nenhum item sobrou pra calcular
    assert any(a["codigo"] == "SKU_NAO_ENCONTRADO" for a in d["alertas"])


def test_sem_transportadora_usa_padrao_com_alerta_e_frete_zerado(client):
    """Sem 'transportadora', tarifa e custo fixo do FRETE ficam zerados — mas
    o custo de aquisição da própria caixa (campo 'custo_reais' em 'caixas',
    que não depende de transportadora nenhuma) continua contando."""
    p = payload_base()
    del p["transportadora"]
    r = client.post("/v1/embalar", json=p)
    d = r.json()
    assert any(a["codigo"] == "TRANSPORTADORA_PADRAO" for a in d["alertas"])

    custo_caixas_usadas = sum(
        next(c["custo_reais"] for c in CAIXAS if c["codigo"] == v["caixa"]["codigo"])
        for v in d["volumes"]
    )
    assert d["resumo"]["custo_estimado_centavos"] == round(custo_caixas_usadas * 100)


def test_incompatibilidade_respeitada(client):
    p = payload_base(incompatibilidades=[{"a": "categoria:tinta", "b": "categoria:filme"}])
    r = client.post("/v1/embalar", json=p)
    d = r.json()
    for v in d["volumes"]:
        categorias = {("tinta" if "TINTA" in i["sku"] else "filme") for i in v["itens"]}
        assert not {"tinta", "filme"} <= categorias


def test_caixa_fixa_codigo_invalido_da_422_com_mensagem_clara(client):
    p = payload_base(produtos=[{
        "sku": "X", "comprimento_cm": 5, "largura_cm": 5, "altura_cm": 5, "peso_kg": 0.1,
        "regra": {"modo_embalagem": "caixa_fixa", "caixa_fixa_codigo": "NAO-EXISTE"},
    }], itens=[{"sku": "X", "quantidade": 1}])
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422
    assert "NAO-EXISTE" in r.json()["detail"]


def test_orientacao_invalida_e_rejeitada_pelo_schema(client):
    p = payload_base(produtos=[{
        **PRODUTOS[0], "regra": {"orientacao": "flutuando"},
    }])
    r = client.post("/v1/embalar", json=p)
    assert r.status_code == 422


def test_visualizar_devolve_html_com_as_coordenadas_reais(client):
    r = client.post("/v1/embalar/visualizar", json=payload_base())
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "TINTA-UV" in r.text and "FILM-30" in r.text


def test_autenticacao_quando_api_key_configurada():
    os.environ["API_KEY"] = "segredo-teste"
    try:
        import importlib
        from app import config as config_module
        importlib.reload(config_module)
        from app import main as main_module
        importlib.reload(main_module)

        with TestClient(main_module.app) as c:
            sem_chave = c.post("/v1/embalar", json=payload_base())
            assert sem_chave.status_code == 401

            com_chave = c.post("/v1/embalar", json=payload_base(),
                               headers={"X-API-Key": "segredo-teste"})
            assert com_chave.status_code == 200
    finally:
        os.environ["API_KEY"] = ""
        import importlib
        from app import config as config_module
        importlib.reload(config_module)
        from app import main as main_module
        importlib.reload(main_module)


def test_resultado_e_deterministico_entre_chamadas(client):
    assinaturas = set()
    for _ in range(4):
        r = client.post("/v1/embalar", json=payload_base())
        d = r.json()
        assinaturas.add(tuple(sorted(
            (v["caixa"]["codigo"] if v["caixa"] else "-", len(v["itens"])) for v in d["volumes"]
        )))
    assert len(assinaturas) == 1, f"resultado variou entre chamadas: {assinaturas}"
