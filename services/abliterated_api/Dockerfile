FROM python:3.12-slim
RUN useradd -m app
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY models.yaml .
COPY web web
COPY presets presets
ENV ABLIT_DATA_DIR=/appdata
EXPOSE 8080
# --no-access-log: nem a linha de acesso vai para o log (zero retenção também nos logs)
COPY deploy/entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
