# Host FUSE and Shared Mount Propagation Guide

This document explains the storage layer architecture used in **MMS Server Compose**, including FUSE kernel drivers, shared mount propagation (`rshared`), and the MergerFS union hierarchy.

---

## 1. Storage Architecture Hierarchy

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                            Cloud Object Storage                             │
│       ┌──────────────────────┐               ┌──────────────────────┐       │
│       │      MEGA Remote     │               │    S3 / S4 Remote    │       │
│       └──────────┬───────────┘               └──────────┬───────────┘       │
└──────────────────┼──────────────────────────────────────┼───────────────────┘
                   │ rclone mount                         │ rclone mount
                   ▼                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          Container: `mms-rclone`                            │
│           • Mounts MEGA -> `/mnt/remote/mega`                               │
│           • Mounts S3   -> `/mnt/remote/s3`                                 │
│           • Cache: `/scratch/rclone/cache` (on 60 GB scratch disk)          │
│           • Host Propagation: `${DATA_PATH}/mounts:/mnt/remote:rshared`     │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                                       ▼ (Exposed via host kernel FUSE)
┌─────────────────────────────────────────────────────────────────────────────┐
│                         Container: `mms-mergerfs`                           │
│           • Sources: `/mnt/remote/*`                                        │
│           • Destination: `/mnt/merged`                                      │
│           • Policy: `category.create=mfs`, `cache.files=partial`            │
│           • Host Propagation: `${DATA_PATH}/merged:/mnt/merged:rshared`     │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │
                        ┌──────────────┴──────────────┐
                        │ Unified Media Mount         │
                        │ (`/media:ro,rshared`)       │
                        ▼                             ▼
              ┌──────────────────┐           ┌──────────────────┐
              │     Jellyfin     │           │       Plex       │
              └──────────────────┘           └──────────────────┘
```

---

## 2. Host Linux Kernel Prerequisites

Containers that mount FUSE filesystems (`rclone`, `mergerfs`) require host kernel support:

### A. Enable Host `/dev/fuse`
Verify `/dev/fuse` exists and has permissions:
```bash
ls -la /dev/fuse
# Expected: crw-rw-rw- 1 root fuse 10, 229 ... /dev/fuse
```
If missing, load the kernel module:
```bash
sudo modprobe fuse
echo "fuse" | sudo tee -a /etc/modules
```

### B. Allow Other Users in `/etc/fuse.conf`
For `allow_other` mounts to function across container boundaries, uncomment or add `user_allow_other`:
```bash
sudo sed -i 's/#user_allow_other/user_allow_other/' /etc/fuse.conf
if ! grep -q "^user_allow_other" /etc/fuse.conf; then
  echo "user_allow_other" | sudo tee -a /etc/fuse.conf
fi
```

### C. Shared Mount Propagation (`rshared`)
Docker containers sharing mounts with downstream containers or the host require mount propagation set to `rshared`. For `${DATA_PATH}/mounts` and `${DATA_PATH}/merged`:
Ensure the parent filesystem on the host is marked as shared:
```bash
sudo mount --make-rshared /
# Or mark the specific mount point:
sudo mount --make-rshared /var/lib/mms
```

---

## 3. MergerFS Mount Options Explained

The `mergerfs` container uses the following parameters:

```text
allow_other,use_ino,cache.files=partial,dropcacheonclose=true,category.create=mfs,minfreespace=10G,fsname=mms-mergerfs
```

- `allow_other`: Enables non-root containers (e.g. Jellyfin/Plex running as UID 1000) to read files.
- `use_ino`: Instructs mergerfs to provide real inode numbers, preventing Plex scanner duplicate library loops.
- `cache.files=partial`: Enables read caching while preserving memory efficiency for large streaming media.
- `dropcacheonclose=true`: Drops page cache immediately when a media stream closes, keeping RAM free on media servers.
- `category.create=mfs`: Most Free Space policy for write operations.
- `minfreespace=10G`: Avoids filling up any underlying branch beyond safe thresholds.

---

## 4. Troubleshooting Zombie Mounts

If a container crashes or is abruptly killed (`kill -9`), stale FUSE mountpoints can lock the host path (`Transport endpoint is not connected`).

To cleanly recover without rebooting:
```bash
sudo fusermount3 -u -z /var/lib/mms/merged
sudo fusermount3 -u -z /var/lib/mms/mounts/mega
sudo fusermount3 -u -z /var/lib/mms/mounts/s3
```
Then restart the compose stack:
```bash
docker compose restart rclone mergerfs
```
