#!/bin/sh
set -eu

BRANCHES="${MERGERFS_BRANCHES:-/mnt/remote/*}"
MOUNT_POINT="${MERGERFS_MOUNT:-/mnt/merged}"
OPTIONS="${MERGERFS_OPTIONS:-allow_other,use_ino,cache.files=partial,dropcacheonclose=true,category.create=mfs,minfreespace=10G,fsname=mms-mergerfs}"

mkdir -p "${MOUNT_POINT}"

cleanup() {
    echo "[mergerfs] Caught termination signal, unmounting ${MOUNT_POINT}..."
    if mountpoint -q "${MOUNT_POINT}" 2>/dev/null; then
        fusermount3 -u -z "${MOUNT_POINT}" || true
    fi
    echo "[mergerfs] Clean unmount completed."
    exit 0
}

trap cleanup INT TERM QUIT

echo "[mergerfs] Waiting for source mount branches in /mnt/remote..."
# Ensure at least one branch path exists
for i in $(seq 1 30); do
    # Check if there are directories in /mnt/remote
    if [ -d "/mnt/remote/mega" ] || [ -d "/mnt/remote/s3" ]; then
        echo "[mergerfs] Detected remote mount directories after ${i} seconds."
        break
    fi
    sleep 1
done

# If no mounts exist yet, create fallback directories to allow union mount initialization
mkdir -p /mnt/remote/mega /mnt/remote/s3 /mnt/remote/local

echo "[mergerfs] Mounting union from [${BRANCHES}] to [${MOUNT_POINT}] with options [${OPTIONS}]..."
# Run mergerfs in foreground with -f
exec mergerfs -f -o "${OPTIONS}" "${BRANCHES}" "${MOUNT_POINT}"
