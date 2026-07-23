# Motor de Embalagem — API universal de cálculo

Serviço HTTP de cálculo puro: recebe produtos + catálogo de caixas em JSON, devolve quantas
caixas usar, o que vai em cada uma, o layout 3D exato e o custo estimado.

**Sem banco de dados. Sem estado entre chamadas.** Cada requisição já vem com tudo que o
cálculo precisa — isso é o que torna o serviço embutível em qualquer sistema (Next.js,
WordPress, um ERP legado, um script isolado).

> 📖 **Documentação completa:** abra `docs/documentacao.html` no navegador.

---

## Subir em 3 comandos

```bash
cp .env.example .env        # preencha API_KEY
docker compose up -d --build
curl http://localhost:8000/v1/saude
```

Sem Docker: `pip install -r requirements.txt` e
`uvicorn app.main:app --host 0.0.0.0 --port 8000`.

Documentação interativa (Swagger): `http://localhost:8000/docs`

## Testar

```bash
docker compose exec api python -m pytest tests/ -v
```

34 testes: 20 de geometria pura (`tests/test_motor.py`) e 14 da API HTTP
(`tests/test_api.py`) — nenhum precisa de banco em lugar nenhum.

## Chamar

```bash
curl -X POST http://localhost:8000/v1/embalar \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: sua-chave' \
  -d '{
    "itens": [{"sku": "TINTA-UV", "quantidade": 2}],
    "caixas": [{"codigo": "CX-01", "comprimento_cm": 31, "largura_cm": 27,
                "altura_cm": 17, "carga_max_kg": 15}],
    "produtos": [{"sku": "TINTA-UV", "comprimento_cm": 6, "largura_cm": 6,
                  "altura_cm": 18, "peso_kg": 0.9}]
  }'
```

`caixas` e `produtos` são **obrigatórios em toda requisição** — não existe catálogo
persistido nesta API. Quem mantém o catálogo (produtos, dimensões, regras, caixas) é o seu
próprio sistema; esta API só resolve a geometria e o custo a cada chamada.

Use `peso_taxavel_kg` de cada volume na cotação — a transportadora cobra pelo maior entre
peso real e cubado, e o motor já fez essa conta.

---

## O campo que ninguém deve esquecer

`transportadora.custo_fixo_volume_reais` (opcional, mas importante). Sem ele, minimizar peso
cubado empurra o algoritmo a picotar o pedido em caixinhas — peso cubado é calculado a partir
do *tamanho da caixa*, não do conteúdo, então duas caixas menores quase sempre somam menos
volume que uma maior. Este campo é o custo real de despachar um volume a mais (frete mínimo +
coleta + mão de obra); sem ele preenchido, o layout ainda é correto, mas o custo estimado não
reflete sua operação. Detalhes com números reais em `docs/documentacao.html`.

---

## Estrutura

```
app/
  main.py           API HTTP (FastAPI) — só /v1/embalar, /v1/embalar/visualizar, /v1/saude
  payload.py        Modelos de entrada (cm/kg/reais) + conversão pro motor (mm/g/centavos)
  visualizacao.py   Gera o HTML com o layout 3D real a partir do resultado do motor
  motor/            Geometria + custo puros — não conhece HTTP nem JSON
tests/
  test_motor.py     20 testes de geometria (bin packing, orientação, empilhamento, custo)
  test_api.py       14 testes da API HTTP
docs/
  documentacao.html Documentação completa da API
  tester.html       Testador standalone (catálogos de teste em IndexedDB no navegador)
```

O motor (`app/motor/`) não sabe que existe FastAPI, JSON ou HTTP — ele só recebe objetos
Python e devolve posições. Isso o torna testável isoladamente e, em teoria, reaproveitável
atrás de qualquer outra interface (CLI, fila de mensagens, etc.), não só HTTP.

## Requisitos

Docker e Docker Compose. Sem Docker: só Python 3.11+ e as dependências do
`requirements.txt` — nenhum banco de dados em lugar nenhum.

---

## Hospedar no Railway

Como a API não tem banco nenhum, é o serviço mais simples possível de hospedar — não
precisa de addon de Postgres, não precisa de volume persistente, é um único serviço stateless.

### Passo a passo

1. **Suba este projeto pro GitHub** (Railway faz deploy a partir de um repositório — ou,
   se preferir sem Git, use a CLI: `npm i -g @railway/cli`, depois `railway login` e
   `railway up` dentro da pasta do projeto).

2. **No painel do Railway:** *New Project → Deploy from GitHub repo* → selecione o repositório.
   O Railway detecta o `Dockerfile` automaticamente (o `railway.json` incluído já aponta pra
   ele e configura o health check em `/v1/saude`).

3. **Configure as variáveis de ambiente** (aba *Variables* do serviço):

   | Variável | Valor sugerido |
   |---|---|
   | `API_KEY` | uma chave forte sua |
   | `CORS_ORIGINS` | `*` pra testar, ou a URL do seu front-end em produção |
   | `TEMPO_MAX_MS` | `800` |
   | `TEMPO_TETO_MS` | `5000` |

   Não defina `PORT` — o Railway injeta essa variável sozinho, e o `Dockerfile` já está
   preparado pra escutar nela (`--port ${PORT:-8000}`).

4. **Gere um domínio público:** aba *Settings → Networking → Generate Domain*. Sem isso o
   serviço roda mas fica sem URL acessível de fora.

5. **Teste:**
   ```bash
   curl https://seu-app.up.railway.app/v1/saude
   # {"status":"ok"}
   ```

### Por que isso importa

Plataformas como Railway, Render e Fly atribuem a porta **dinamicamente** via variável
`PORT` — se a aplicação insistir em escutar numa porta fixa (8000, por exemplo), o health
check da plataforma nunca encontra o processo, mesmo com o container "rodando" por dentro.
Foi por isso que o `CMD` do `Dockerfile` usa `${PORT:-8000}`: usa o que a plataforma mandar,
e cai em 8000 como padrão quando ninguém definir nada (rodando local ou via
`docker compose`).

### Se o deploy aparecer saudável mas a URL não responder

Sintoma clássico de porta errada. Confira nos logs do Railway se o Uvicorn subiu na mesma
porta que aparece em *Settings → Networking*. Se não bater, force um redeploy depois de
confirmar que não há `PORT` fixado manualmente nas variáveis (deixe o Railway controlar
isso sozinho).

