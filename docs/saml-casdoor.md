# SAML 2.0 Single Sign-On (SSO) with Casdoor and Forward-Auth

This guide documents the integration between the **MMS Server Compose** reverse proxy layer and the **Casdoor** Identity Provider (IdP) hosted on Tencent Cloud at `https://auth.sharmasecure.net`.

---

## 1. Architectural Overview

```
                        ┌────────────────────────────────────────────────────────┐
                        │                   Client Browser / App                 │
                        └───────────────┬────────────────────────┬───────────────┘
                                        │ (1) HTTPS Request       │ (4) SAML Response POST
                                        ▼                        ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              Traefik Reverse Proxy (v3)                                │
│                                                                                        │
│   ┌────────────────────────────────────────────────────────────────────────────────┐   │
│   │ Native Client Bypass Check:                                                    │   │
│   │  • Plex: Headers/Query `X-Plex-Token` present                                  │   │
│   │  • Jellyfin: Headers `X-Emby-Token` or `Authorization: MediaBrowser ...`       │   │
│   │  • Cloudreve/Teldrive: Path `/dav`, `/webdav`, `/api/...` with Bearer token    │   │
│   └──────────────────────┬─────────────────────────────────┬───────────────────────┘   │
│                          │ Bypassed (Direct)               │ Gated by SAML             │
│                          ▼                                 ▼                           │
│                 ┌─────────────────┐             ┌─────────────────────┐                │
│                 │ Upstream App    │             │ forwardAuth Filter  │                │
│                 │ (Plex/Jellyfin) │             │ `saml-forward-auth` │                │
│                 └─────────────────┘             └──────────┬──────────┘                │
└────────────────────────────────────────────────────────────┼───────────────────────────┘
                                                             │
                                   ┌─────────────────────────┴───────────────────────────┐
                                   │ (2) Verify Cookie `_mms_saml_session`               │
                                   │     Valid -> HTTP 200 (allow)                       │
                                   │     Invalid -> 302 Redirect to Casdoor              │
                                   ▼                                                     │
┌────────────────────────────────────────────────────────────────────────┐               │
│                  Casdoor IdP (https://auth.sharmasecure.net)           │               │
│                                                                        │               │
│  • Authenticates user against organization directory                   │               │
│  • Issues signed SAML 2.0 Assertion POST to ACS endpoint               │               │
└────────────────────────────────────────────────────────────────────────┘               │
                                   ▲                                                     │
                                   └─────────────────────────────────────────────────────┘
```

---

## 2. Service Provider (SP) Endpoints & Configuration

Configure the following parameters in your Casdoor Application console (`https://auth.sharmasecure.net`):

| Parameter | Value | Description |
|---|---|---|
| **Entity ID / Issuer** | `urn:mms:server:saml` (or `https://auth.sharmasecure.net/saml/sp/mms`) | Unique SAML SP identifier |
| **Assertion Consumer Service (ACS) URL** | `https://auth.yourdomain.com/saml/acs` | Endpoint where Casdoor POSTs SAML response |
| **Binding** | `urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST` | HTTP-POST binding for assertion delivery |
| **Single Logout (SLO) URL** | `https://auth.yourdomain.com/saml/logout` | Clears local session cookie |
| **SP Metadata URL** | `https://auth.yourdomain.com/saml/metadata` | Public XML metadata descriptor |
| **NameID Format** | `urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified` | User identity attribute mapping |

### Attribute Statements

Ensure Casdoor includes the following attributes in the SAML assertion:
- `username` or `NameID`: Primary user identifier.
- `email`: User email address.
- `displayName`: User full or friendly name.
- `groups` or `roles`: Team memberships passed down in `X-Auth-Groups`.

---

## 3. Native Client Bypass & Token Caveats

Web-based SAML authentication redirects users through interactive HTML browser login pages. **Native media clients and WebDAV synchronizers do not support interactive web browser redirects.** Applying strict forward-auth across entire domains breaks native apps.

### A. Plex Media Server Native App Bypass
- **Problem**: Apple TV, Android TV, Roku, iOS/iPadOS, and Plex Media Player authenticate using Plex.tv OAuth and communicate via signed API tokens. If Traefik intercepts API calls with a SAML redirect, playback and library discovery immediately fail.
- **Solution**: Traefik evaluates request headers and query parameters before invoking forward-auth.
- **Bypass Matcher**:
  ```yaml
  Rule: Host(`plex.yourdomain.com`) && (
    HeadersRegexp(`X-Plex-Token`, `.+`) ||
    QueryRegexp(`X-Plex-Token`, `.+`) ||
    PathPrefix(`/video/:/transcode/universal`) ||
    PathPrefix(`/media/providers`) ||
    PathPrefix(`/:/timeline`)
  )
  ```
  Web browser sessions without `X-Plex-Token` remain strictly protected behind Casdoor SAML SSO.

### B. Jellyfin Native App Bypass
- **Problem**: Native Jellyfin clients (Jellyfin Media Player, Swiftfin, Android TV) authenticate via `/Users/authenticatebyname` and pass `X-Emby-Token` or an `Authorization: MediaBrowser Client=..., Token=...` header.
- **Solution**:
  ```yaml
  Rule: Host(`jellyfin.yourdomain.com`) && (
    HeadersRegexp(`X-Emby-Token`, `.+`) ||
    HeadersRegexp(`Authorization`, `MediaBrowser.*`) ||
    PathPrefix(`/Users/authenticatebyname`) ||
    PathPrefix(`/System/Info/Public`) ||
    PathPrefix(`/Branding/Configuration`)
  )
  ```

### C. Cloudreve & Teldrive WebDAV / API Bypass
- **Problem**: WebDAV clients (Finder, Cyberduck, rclone) use HTTP Basic Auth on `/dav` or `/webdav`. Mobile apps use API Bearer tokens on `/api/v1/...`.
- **Solution**:
  ```yaml
  Rule: Host(`cloudreve.yourdomain.com`) && (
    PathPrefix(`/dav`) ||
    PathPrefix(`/webdav`) ||
    PathPrefix(`/api/v1/file/download`) ||
    HeadersRegexp(`Authorization`, `Bearer .+`)
  )
  ```

---

## 4. Session Cookie Specification

The `saml-forward-auth` bridge generates an encrypted, tamper-evident session cookie:

- **Cookie Name**: `_mms_saml_session` (configurable via `COOKIE_NAME`).
- **Signature Algorithm**: HMAC-SHA256 using `COOKIE_SECRET`.
- **Attributes**:
  - `HttpOnly`: Prevents JavaScript access (XSS mitigation).
  - `Secure`: Required for HTTPS transmission.
  - `SameSite=Lax`: Balances cross-site redirect safety with seamless ACS POST login.
  - `Domain`: Configurable (e.g. `.yourdomain.com`) to allow unified SSO across all subdomains.
- **Lifetime**: Configurable via `SESSION_LIFETIME_SECONDS` (default: 86400 seconds / 24 hours).

---

## 5. Metadata Verification

Once the stack is running, inspect your SP metadata XML by issuing:
```bash
curl -s https://auth.yourdomain.com/saml/metadata | xmllint --format -
```

Confirm that `<md:AssertionConsumerService>` reflects your external public HTTPS domain.
