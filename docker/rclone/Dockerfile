FROM alpine:3.21

LABEL org.opencontainers.image.title="mms-rclone" \
      org.opencontainers.image.description="Multi-cloud FUSE storage mount daemon for MEGA and S3/S4" \
      org.opencontainers.image.source="https://github.com/sharmasecureservicesusa/mms-server-compose" \
      org.opencontainers.image.licenses="Apache-2.0"

# hadolint ignore=DL3018
RUN apk add --no-cache \
        ca-certificates \
        fuse3 \
        rclone \
        tini

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD pgrep -f "rclone mount" > /dev/null || exit 1

ENTRYPOINT ["/sbin/tini", "--", "/usr/local/bin/entrypoint.sh"]
