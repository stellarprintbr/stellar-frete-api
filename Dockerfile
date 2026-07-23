FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# usuário sem privilégio: se a aplicação for comprometida, o atacante não é root
RUN useradd -m -u 1000 stellar && chown -R stellar:stellar /srv
USER stellar

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD sh -c 'curl -fsS http://localhost:${PORT:-8000}/v1/saude || exit 1'

# Sem banco, sem espera por nada externo — o processo sobe e já está pronto.
# workers = 2x núcleos + 1 é um bom ponto de partida; ajuste medindo.
#
# ${PORT:-8000}: plataformas como Railway, Render e Fly injetam a variável
# PORT em tempo de execução e esperam que a aplicação escute exatamente nela
# — ignorar isso faz o health check da plataforma nunca encontrar o processo,
# mesmo com o container "rodando" perfeitamente por dentro. Localmente (sem
# PORT definida) cai no padrão 8000, igual antes.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]
