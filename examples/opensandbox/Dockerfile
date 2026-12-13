FROM python:3.11-slim
WORKDIR /opt/example
RUN python -m pip install --disable-pip-version-check --no-cache-dir "opensandbox-server==1.2.0"
COPY server.toml ./
ENTRYPOINT ["opensandbox-server", "--config", "/opt/example/server.toml"]
