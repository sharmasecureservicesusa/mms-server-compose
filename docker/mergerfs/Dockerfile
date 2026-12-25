FROM debian:bookworm-slim

LABEL org.opencontainers.image.title="mms-mergerfs" \
      org.opencontainers.image.description="MergerFS union filesystem daemon for unified media storage" \
      org.opencontainers.image.source="https://github.com/sharmasecureservicesusa/mms-server-compose" \
      org.opencontainers.image.licenses="Apache-2.0"

# hadolint ignore=DL3008
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        fuse3 \
        mergerfs \
        tini && \
    rm -rf /var/lib/apt/lists/*

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD mountpoint -q /mnt/merged || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]
