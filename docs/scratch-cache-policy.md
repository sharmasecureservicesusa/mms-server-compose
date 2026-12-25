# 60 GB Scratch & Cache Disk Allocation Policy

This document describes the sizing, layout, and eviction policies for the **60 GB high-speed scratch disk** (`SCRATCH_PATH`).

---

## 1. Capacity Budget Breakdown (60 GB Total)

| Component | Path | Quota / Soft Limit | Purpose |
|---|---|---|---|
| **Rclone VFS Cache** | `${SCRATCH_PATH}/rclone/cache` | **45 GB** (`--vfs-cache-max-size 45G`) | Full read/write caching for cloud remotes |
| **Plex Transcodes** | `${SCRATCH_PATH}/plex/transcode` | **5 GB** | Temporary chunk buffer during active playback |
| **Jellyfin Transcodes** | `${SCRATCH_PATH}/jellyfin/transcode` | **5 GB** | Real-time HLS/DASH video transcode segments |
| **Cloudreve Staging** | `${SCRATCH_PATH}/cloudreve/temp` | **3 GB** | Multipart chunk assembly before cloud upload |
| **Teldrive Cache** | `${SCRATCH_PATH}/teldrive/cache` | **2 GB** | Telegram chunk streaming buffer |
| **Reserved Headroom** | System / Inodes | **~2 GB** | Prevents complete filesystem exhaustion |

---

## 2. Host Storage Mount Recommendations

The 60 GB scratch disk should ideally reside on a dedicated NVMe or fast SSD block storage volume mounted with `noatime,nodiratime,discard`:

```bash
# Example /etc/fstab entry for dedicated 60GB scratch partition:
UUID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx  /mnt/scratch  ext4  defaults,noatime,nodiratime,discard,errors=remount-ro  0  2
```

Ensure directory permissions allow container UID 1000 and root:
```bash
sudo mkdir -p /mnt/scratch/{rclone/cache,plex/transcode,jellyfin/transcode,jellyfin/cache,cloudreve/temp,teldrive/cache}
sudo chown -R 1000:1000 /mnt/scratch
sudo chmod -R 775 /mnt/scratch
```

---

## 3. Cache Eviction & Retention Logic

1. **Rclone VFS**:
   - Rclone manages its own cache size dynamically via `--vfs-cache-max-size 45G` and `--vfs-cache-max-age 24h`.
   - When the cache directory exceeds 45 GB, Rclone prunes the least recently used (LRU) files until usage falls below the threshold.
2. **Plex & Jellyfin Transcoding**:
   - Transcoding chunks (`.ts`, `.m4s`) are automatically deleted by the media servers when playback stops or clients jump forward in the timeline.
   - A systemd tmpfiles or cron job can be enabled to prune files older than 2 hours in case of abnormal client disconnects:
     ```bash
     find /mnt/scratch/plex/transcode /mnt/scratch/jellyfin/transcode -type f -mmin +120 -delete
     ```
