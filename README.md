# MMS Server Compose (`mms-server-compose`)

Multi-cloud Media and Storage (MMS) production stack orchestrated with Docker Compose, featuring unified FUSE cloud storage mounts (MEGA, S3/S4, and Teldrive via Rclone & MergerFS), automated 60 GB scratch caching, media servers (Jellyfin and Plex), cloud drive frontends (Cloudreve and Teldrive), and a Traefik reverse proxy integrated with Casdoor SAML 2.0 Single Sign-On (`https://auth.sharmasecure.net`).

---

## Architecture

```
                                  Internet
                                     │ (HTTPS :443 / HTTP :80)
                                     ▼
                      ┌──────────────────────────────┐
                      │   Traefik v3 Reverse Proxy   │
                      │   (Automatic Let's Encrypt)  │
                      └──────────────┬───────────────┘
                                     │
           ┌─────────────────────────┼─────────────────────────┐
           │ Gated by forwardAuth    │ Native Bypass Matchers  │
           ▼                         │ (API Tokens / WebDAV)   │
┌──────────────────────┐             │                         │
│  saml-forward-auth   │             │                         │
│  (Casdoor SAML 2.0)  │             │                         │
│  auth.sharmasecure   │             │                         │
└──────────────────────┘             │                         │
           │                         ▼                         ▼
           │ Auth OK   ┌────────────────────────┐  ┌───────────────────────┐
           └──────────►│  Web Applications:     │  │ Native Clients:       │
                       │   • Cloudreve (:5212)  │  │   • Plex Native App   │
                       │   • Teldrive  (:8080)  │  │   • Jellyfin Media    │
                       │   • Jellyfin  (:8096)  │  │   • WebDAV Sync       │
                       │   • Plex Web  (:32400) │  │   • REST API Clients  │
                       └───────────┬────────────┘  └───────────┬───────────┘
                                   │                           │
                                   └─────────────┬─────────────┘
                                                 │
                                                 ▼ Media Playback / Files
                                    ┌────────────────────────┐
                                    │    MergerFS Mount      │
                                    │      `/mnt/merged`     │
                                    └────────────┬───────────┘
                                                 │
                               ┌─────────────────┴─────────────────┐
                               ▼                                   ▼
                    ┌─────────────────────┐             ┌─────────────────────┐
                    │  MEGA Remote Mount  │             │   S3/S4 Remote Mount│
                    │  `/mnt/remote/mega` │             │   `/mnt/remote/s3`  │
                    └──────────┬──────────┘             └──────────┬──────────┘
                               │                                   │
                               └─────────────────┬─────────────────┘
                                                 │ VFS Full Read/Write Cache
                                                 ▼
                                    ┌────────────────────────┐
                                    │  60 GB Scratch Disk    │
                                    │    `${SCRATCH_PATH}`   │
                                    │  (NVMe / High-Speed)   │
                                    └────────────────────────┘
```

---

## 1. Host Linux FUSE & Mount Propagation Setup

Containers mounting FUSE filesystems (`rclone` and `mergerfs`) require kernel FUSE access and shared mount propagation (`rshared`) on the host.

### Step 1: Enable `/dev/fuse` and load kernel module
```bash
sudo modprobe fuse
echo "fuse" | sudo tee -a /etc/modules
ls -la /dev/fuse
```

### Step 2: Enable `user_allow_other` in `/etc/fuse.conf`
`mergerfs` and `rclone` use `--allow-other` so downstream containers (Plex, Jellyfin, Cloudreve) running as unprivileged users can access mounted files:
```bash
sudo sed -i 's/#user_allow_other/user_allow_other/' /etc/fuse.conf
if ! grep -q "^user_allow_other" /etc/fuse.conf; then
  echo "user_allow_other" | sudo tee -a /etc/fuse.conf
fi
```

### Step 3: Enable Shared Mount Propagation on Host
For Docker volumes using `:rshared`, ensure the parent mount point on the host is marked as shared:
```bash
sudo mount --make-rshared /
# Or specifically for the data root directory:
sudo mount --make-rshared /var/lib/mms
```

---

## 2. 60 GB Scratch & Cache Disk Setup

This stack relies on a dedicated **60 GB scratch disk** mounted at `SCRATCH_PATH` (e.g. `/mnt/scratch`) to provide high-speed I/O for Rclone VFS writeback caching, media transcoding, and upload chunk staging without wearing down primary OS storage.

### Sizing and Budget Allocation

| Consumer | Quota / Limit | Purpose |
|---|---|---|
| **Rclone VFS Cache** | **45 GB** (`RCLONE_VFS_CACHE_MAX_SIZE=45G`) | Active read/write chunk cache for MEGA & S3/S4 |
| **Plex Transcodes** | **5 GB** | Active playback HLS/DASH buffer |
| **Jellyfin Transcodes** | **5 GB** | Active playback segments & subtitle burn-ins |
| **Cloudreve Staging** | **3 GB** | Chunk staging buffer before remote upload |
| **Teldrive Cache** | **2 GB** | Telegram chunk streaming buffer |

### Initializing the Scratch Mount
```bash
sudo mkdir -p /mnt/scratch/{rclone/cache,plex/transcode,jellyfin/transcode,jellyfin/cache,cloudreve/temp,teldrive/cache}
sudo chown -R 1000:1000 /mnt/scratch
sudo chmod -R 775 /mnt/scratch
```

---

## 3. Casdoor SAML 2.0 Single Sign-On (SSO) Setup

Web sessions are protected behind **Casdoor IdP** hosted on Tencent Cloud at `https://auth.sharmasecure.net` via Traefik's `forwardAuth` middleware and `saml-forward-auth`.

### Casdoor Application Settings

1. Log into your Casdoor admin portal at `https://auth.sharmasecure.net`.
2. Navigate to **Applications** and select or create your application.
3. Configure the SAML parameters:
   - **Entity ID / Issuer**: `urn:mms:server:saml` (matches `SAML_ENTITY_ID` in `.env`)
   - **Assertion Consumer Service (ACS) URL**: `https://auth-sso.sharmasecure.net/saml/acs` (matches `SAML_ACS_URL`)
   - **Single Logout URL**: `https://auth-sso.sharmasecure.net/saml/logout`
   - **Metadata Endpoint**: `https://auth-sso.sharmasecure.net/saml/metadata`
   - **Binding**: `HTTP-POST`
   - **NameID Format**: `urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified`

### Native Client Bypass & Token Caveats

Native clients (Plex for Apple TV/Roku/Smart TVs, Jellyfin Media Player, WebDAV clients, mobile REST apps) cannot complete multi-step SAML browser redirections.

Traefik evaluates explicit bypass rules:
- **Plex Native Apps**: Bypasses SAML when request contains header or query parameter `X-Plex-Token` or targets transcode/timeline endpoints.
- **Jellyfin Native Apps**: Bypasses SAML when request contains header `X-Emby-Token` or `Authorization: MediaBrowser ...` or API authentication endpoints (`/Users/authenticatebyname`).
- **WebDAV / API Sync**: Bypasses SAML for `/dav`, `/webdav`, and download streams with Bearer tokens.

For in-depth technical documentation, see [`docs/saml-casdoor.md`](docs/saml-casdoor.md).

---

## 4. GitHub Organization Secret Repository-Access Settings

The multi-arch CI/CD workflow (`.github/workflows/build-and-publish.yml`) publishes images to Docker Hub under `sharmasecureservicesusa` using the organization secret `DOCKERHUB_TOKEN_SBXEN`.

### Ensuring Secret Access to this Repository

If the build pipeline fails with:
```text
FATAL: DOCKERHUB_TOKEN_SBXEN is not configured or not shared with this repository.
```

Follow these manual steps in GitHub:
1. Navigate to **Organization Settings**:
   `https://github.com/organizations/sharmasecureservicesusa/settings/secrets/actions`
2. Click on the **`DOCKERHUB_TOKEN_SBXEN`** secret.
3. Under **Repository access**:
   - Change access from *Private repositories only* or specific selections to include **`sharmasecureservicesusa/mms-server-compose`** (or choose **All repositories**).
4. Verify the secret value contains a valid Docker Hub Personal Access Token (PAT) for user `sharmasecureservicesusa` with `Read & Write` repository permissions.

---

## 5. Making GHCR and Docker Hub Packages Public

Both registries should be configured to serve public images so production servers can pull them without credential friction.

### A. GitHub Container Registry (GHCR)
By default, newly published packages in GHCR inherit private visibility from organization defaults.
1. Navigate to **Organization Packages**:
   `https://github.com/orgs/sharmasecureservicesusa/packages`
2. Click on each published package:
   - `mms-server-compose/rclone`
   - `mms-server-compose/mergerfs`
   - `mms-server-compose/saml-forward-auth`
3. Click **Package settings** (in the right sidebar).
4. Scroll to **Danger Zone** -> click **Change visibility** -> select **Public**.
5. Under **Repository access**, ensure the package is linked to `sharmasecureservicesusa/mms-server-compose`.

### B. Docker Hub
1. Log into [hub.docker.com](https://hub.docker.com) as `sharmasecureservicesusa`.
2. Locate the repositories:
   - `sharmasecureservicesusa/rclone`
   - `sharmasecureservicesusa/mergerfs`
   - `sharmasecureservicesusa/saml-forward-auth`
3. If set to private, navigate to **Settings** -> **Visibility Settings** -> **Make Public**.

---

## 6. Secret Hygiene & Configuration Workflow

- **Never commit `.env` or secrets**: `.env`, `rclone.conf`, SAML certificates, private keys, database dumps, and token caches are strictly ignored in `.gitignore`.
- **Generate strong credentials**: Use `openssl rand -hex 32` or `openssl rand -base64 48` for database passwords, `COOKIE_SECRET`, `TELDRIVE_JWT_SECRET`, and `CLOUDREVE_SESSION_SECRET`.
- **Rclone passwords**: Always obscure passwords using `rclone obscure "my_password"` before saving them to `config/rclone/rclone.conf`.

---

## 7. In-Memory Redis Cache (PCIe SSD Persistence)

The database layer is augmented with a dedicated **Redis 7** service (`mms-redis`) configured for high-throughput caching and persistent state:
- **Storage Target**: Backed by high-speed PCIe SSD block storage via `${DATA_PATH}/redis/data`.
- **Persistence Mode**: Dual AOF (`appendonly yes`, `appendfsync everysec`) and RDB snapshots to guarantee sub-millisecond query responses while surviving host power events.
- **Eviction Policy**: `allkeys-lru` with a 2 GB soft limit, allowing Cloudreve session states, file metadata, and query caches to stay in RAM while older entries are cleanly rotated.
- **Integration**: Cloudreve directly attaches to `redis:6379` using `${REDIS_PASSWORD}`.

---

## 8. Automated Deploy Testing (Docker & Podman)

Every commit and pull request to `main` executes automated end-to-end deploy testing on GitHub-hosted Ubuntu runners (`.github/workflows/deploy-test.yml`):
- **Matrix Testing**: Tests deployment against both **Docker Compose** and **Podman Compose**.
- **FUSE Virtualization**: Initializes kernel FUSE, sets `user_allow_other`, and configures root mount propagation (`rshared`).
- **Smoke Tests**: Verifies Traefik HTTP/HTTPS redirection, SAML Forward-Auth `/healthz`, PostgreSQL readiness (`pg_isready`), and Redis cache connectivity (`PONG`).

---

## 9. Quickstart Deployment

```bash
# 1. Clone repository
git clone https://github.com/sharmasecureservicesusa/mms-server-compose.git
cd mms-server-compose

# 2. Configure environment
cp .env.example .env
nano .env

# 3. Configure cloud storage remotes
cp config/rclone/rclone.conf.example config/rclone/rclone.conf
nano config/rclone/rclone.conf

# 4. Prepare application configs
cp config/cloudreve/conf.ini.example config/cloudreve/conf.ini
cp config/teldrive/config.toml.example config/teldrive/config.toml

# 5. Launch the stack (Docker or Podman)
docker compose up -d
# Or with Podman:
# sudo podman-compose up -d

# 6. Monitor initialization logs
docker compose logs -f rclone mergerfs redis saml-forward-auth
```

---

## Documentation Index

- [`docs/saml-casdoor.md`](docs/saml-casdoor.md): In-depth SAML 2.0 configuration, ACS URLs, and native client bypass specifications.
- [`docs/storage-fuse-mounts.md`](docs/storage-fuse-mounts.md): Host FUSE driver, `rshared` mount propagation, and MergerFS policies.
- [`docs/scratch-cache-policy.md`](docs/scratch-cache-policy.md): Sizing, eviction, and tuning for the 60 GB scratch disk.
