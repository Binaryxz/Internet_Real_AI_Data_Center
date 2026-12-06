# Binary AI OS: console de operação + fábrica (Polimata). Imagem para o Flux.
FROM python:3.12-slim
RUN useradd -m app && apt-get update && apt-get install -y --no-install-recommends util-linux && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY pyproject.toml README.md ./
COPY binary_ai_os binary_ai_os
RUN pip install --no-cache-dir .
COPY blueprints blueprints
RUN for f in blueprints/*/template/requirements.txt; do pip install --no-cache-dir -r "$f"; done
COPY roles roles
COPY models models
COPY mcp mcp
# o pacote instalado acha roles/blueprints pelo repositório: roda a partir do código copiado
ENV PYTHONPATH=/srv BAIOS_DATA_DIR=/appdata BAIOS_HOST=0.0.0.0 BAIOS_PORT=8800
EXPOSE 8800
COPY deploy/entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "--factory", "binary_ai_os.api:create_app", "--host", "0.0.0.0", "--port", "8800", "--no-access-log"]
