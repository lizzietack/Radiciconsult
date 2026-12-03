# syntax=docker/dockerfile:1
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY pyproject.toml requirements.lock ./
# Dependency layer cached independently of source changes.
# Optional build secret "extra_ca": a CA bundle for builds behind a TLS-intercepting proxy.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    mkdir app && touch app/__init__.py && pip install -c requirements.lock ".[dev]"
COPY . .
# Defensive: strip CRLF in case the repo was checked out on Windows without .gitattributes applied.
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    sed -i 's/\r$//' /app/docker-entrypoint.sh && chmod 755 /app/docker-entrypoint.sh \
    && pip install --no-deps . && chown -R app:app /app
USER app
EXPOSE 8000
CMD ["/app/docker-entrypoint.sh", "api"]
