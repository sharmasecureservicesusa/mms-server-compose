FROM alpine:3.21

LABEL org.opencontainers.image.title="mms-mergerfs" \
      org.opencontainers.image.description="MergerFS union filesystem daemon for unified media storage" \
      org.opencontainers.image.source="https://github.com/sharmasecureservicesusa/mms-server-compose" \
      org.opencontainers.image.licenses="Apache-2.0"

# hadolint ignore=DL3018
RUN apk add --no-cache \
        ca-certificates \
        fuse3 \
        mergerfs \
        tini

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD mountpoint -q /mnt/merged || exit 1

ENTRYPOINT ["/sbin/tini", "--", "/usr/local/bin/entrypoint.sh"]
