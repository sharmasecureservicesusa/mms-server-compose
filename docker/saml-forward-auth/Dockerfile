FROM python:3.12-alpine3.21

LABEL org.opencontainers.image.title="mms-saml-forward-auth" \
      org.opencontainers.image.description="SAML 2.0 Forward-Auth bridge for Casdoor and Traefik/Caddy" \
      org.opencontainers.image.source="https://github.com/sharmasecureservicesusa/mms-server-compose" \
      org.opencontainers.image.licenses="Apache-2.0"

WORKDIR /app

# hadolint ignore=DL3018
RUN apk add --no-cache \
        ca-certificates \
        curl \
        libffi && \
    addgroup -S appgroup && \
    adduser -S appuser -G appgroup

COPY requirements.txt .

# hadolint ignore=DL3013
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

USER appuser

EXPOSE 9000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:9000/healthz || exit 1

ENTRYPOINT ["python", "app.py"]
