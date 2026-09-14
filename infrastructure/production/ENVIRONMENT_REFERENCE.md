# Environment Variable Reference

Complete reference for all configuration variables. Every variable used by the
application is documented here with its purpose, required status, and security level.

## Security Levels

| Level | Description |
|-------|-------------|
| **CRITICAL** | Must be set in production. Missing value prevents startup. |
| **REQUIRED** | Should be set in production. Missing value degrades functionality. |
| **OPTIONAL** | Has a sensible default. Can be left unset in development. |
| **SECRET** | Must never be committed to version control. Use secret manager. |

---

## Core Application

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `APP_ENV` | REQUIRED | `development` | Environment: `development`, `staging`, `production` |
| `DEBUG` | OPTIONAL | `true` | Enable debug mode. Must be `false` in production. |
| `APP_VERSION` | OPTIONAL | `0.29.0-rc.1` | Application version string |
| `BUILD_REF` | OPTIONAL | `None` | Build reference for deployment tracking |
| `COMMIT_REF` | OPTIONAL | `None` | Git commit SHA for deployment tracking |
| `API_DOCS_ENABLED` | OPTIONAL | `true` | Enable `/docs` and `/redoc`. Must be `false` in production. |

## Database

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `DATABASE_URL` | CRITICAL | `sqlite+aiosqlite:///./junior_lawyer.db` | PostgreSQL connection URL. Use `postgresql+asyncpg://` for production. |
| `POSTGRES_PASSWORD` | SECRET | — | PostgreSQL password (used in Docker Compose) |

### DATABASE_URL Formats

```bash
# Development (SQLite)
DATABASE_URL=sqlite+aiosqlite:///./junior_lawyer.db

# Production (PostgreSQL)
DATABASE_URL=postgresql+asyncpg://junior_lawyer:SECRET@postgres:5432/junior_lawyer
```

## Frontend

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `FRONTEND_ORIGINS` | REQUIRED | `http://localhost:3000` | Comma-separated CORS origins. Must use HTTPS in production. |
| `API_INTERNAL_URL` | OPTIONAL | `http://localhost:8000` | Internal API URL for Next.js rewrites |

### FRONTEND_ORIGINS Examples

```bash
# Development
FRONTEND_ORIGINS=http://localhost:3000

# Production
FRONTEND_ORIGINS=https://app.legal.example.com

# Multiple origins
FRONTEND_ORIGINS=https://app.example.com,https://admin.example.com
```

## Storage

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `STORAGE_BACKEND` | REQUIRED | `local` | Storage backend: `local`, `s3` |
| `STORAGE_ROOT` | REQUIRED | `./data/documents` | Local document storage path |
| `STORAGE_CACHE_ROOT` | OPTIONAL | `./data/storage-cache` | Local cache path |
| `STORAGE_S3_ENDPOINT_URL` | REQUIRED (S3) | — | S3/MinIO endpoint URL |
| `STORAGE_S3_REGION` | OPTIONAL | `us-east-1` | S3 region |
| `STORAGE_S3_BUCKET` | REQUIRED (S3) | — | S3 bucket name |
| `STORAGE_S3_ACCESS_KEY` | SECRET | — | S3 access key |
| `STORAGE_S3_SECRET_KEY` | SECRET | — | S3 secret key |
| `STORAGE_S3_SECURE` | OPTIONAL | `true` | Use HTTPS for S3 |
| `MAX_UPLOAD_MB` | OPTIONAL | `75` | Maximum upload size in MB |

## OCR

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `OCR_LANGUAGES` | OPTIONAL | `eng+hin` | Tesseract language pack |
| `OCR_DPI` | OPTIONAL | `180` | OCR resolution |
| `OCR_ENABLED` | OPTIONAL | `true` | Enable OCR processing |

## Background Jobs

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `BACKGROUND_JOBS_ENABLED` | OPTIONAL | `false` | Enable background job processing |
| `BACKGROUND_WORKER_POLL_SECONDS` | OPTIONAL | `1.0` | Worker poll interval |
| `BACKGROUND_WORKER_HEARTBEAT_SECONDS` | OPTIONAL | `20` | Worker heartbeat interval |

## Backup

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `BACKUP_ROOT` | REQUIRED | `./data/backups` | Backup storage path |

## Security — CRITICAL

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `SECURITY_ENFORCE_AUTH` | CRITICAL | `false` | Enforce authentication. Must be `true` in production. |
| `SECURITY_AUDIT_HMAC_KEY` | SECRET | — | HMAC key for audit log signing. Min 32 chars. |
| `SECURITY_PRIVACY_HASH_KEY` | SECRET | — | Hash key for PII redaction. Min 32 chars. |
| `SECURITY_BOOTSTRAP_SECRET` | SECRET | — | One-time bootstrap secret. Remove after initial setup. |
| `SECURITY_COOKIE_SECURE` | REQUIRED | `false` | Secure cookies. Must be `true` in production. |
| `SECURITY_COOKIE_SAMESITE` | OPTIONAL | `lax` | Cookie SameSite policy |
| `SECURITY_HSTS_SECONDS` | OPTIONAL | `31536000` | HSTS max-age (1 year) |
| `SECURITY_TRUST_FORWARDED_FOR` | OPTIONAL | `false` | Trust X-Forwarded-For header (only behind proxy) |

## Security — Sessions

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `SECURITY_SESSION_COOKIE_NAME` | OPTIONAL | `jl_session` | Admin session cookie name |
| `SECURITY_SESSION_TOUCH_SECONDS` | OPTIONAL | `60` | Session touch interval |
| `SECURITY_SCRYPT_N` | OPTIONAL | `16384` | scrypt N parameter |
| `SECURITY_SCRYPT_R` | OPTIONAL | `8` | scrypt r parameter |
| `SECURITY_SCRYPT_P` | OPTIONAL | `5` | scrypt p parameter |
| `SECURITY_SCRYPT_DKLEN` | OPTIONAL | `32` | scrypt derived key length |

## Security — Client Portal

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `PORTAL_SESSION_COOKIE_NAME` | OPTIONAL | `jl_client_session` | Portal session cookie name |
| `PORTAL_SESSION_HOURS` | OPTIONAL | `12` | Portal session duration |
| `PORTAL_INVITE_HOURS` | OPTIONAL | `168` | Portal invite expiry (7 days) |

## Rate Limiting

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `RATE_LIMIT_ENABLED` | OPTIONAL | `true` | Enable rate limiting |
| `RATE_LIMIT_BACKEND` | OPTIONAL | `memory` | Backend: `memory` or `redis` |
| `RATE_LIMIT_REDIS_URL` | REQUIRED (redis) | — | Redis URL when backend=redis |
| `RATE_LIMIT_REQUESTS` | OPTIONAL | `300` | General requests per window |
| `RATE_LIMIT_WINDOW_SECONDS` | OPTIONAL | `60` | Rate limit window |
| `RATE_LIMIT_AUTH_REQUESTS` | OPTIONAL | `10` | Auth endpoint requests per window |

### Rate Limiting Examples

```bash
# Memory backend (per-replica, development)
RATE_LIMIT_BACKEND=memory

# Redis backend (shared across replicas, production)
RATE_LIMIT_BACKEND=redis
RATE_LIMIT_REDIS_URL=redis://redis:6379
```

## AI Configuration

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `AI_ENABLED` | OPTIONAL | `false` | Master AI switch |
| `AI_LOCAL_ENABLED` | OPTIONAL | `false` | Enable local AI (Ollama) |
| `AI_LOCAL_BASE_URL` | OPTIONAL | `http://localhost:11434/v1` | Local AI endpoint |
| `AI_LOCAL_API_KEY` | SECRET | — | Local AI API key |
| `AI_LOCAL_MODEL` | OPTIONAL | `local-legal-model` | Local model name |
| `AI_REMOTE_ENABLED` | OPTIONAL | `false` | Enable remote AI |
| `AI_REMOTE_BASE_URL` | SECRET | — | Remote AI endpoint |
| `AI_REMOTE_API_KEY` | SECRET | — | Remote AI API key |
| `AI_REMOTE_API_KEY_FALLBACKS` | SECRET | — | Comma-separated fallback keys |
| `AI_REMOTE_MODEL` | SECRET | — | Remote model name |
| `AI_DEFAULT_MAX_SOURCES` | OPTIONAL | `12` | Max sources per query |
| `AI_DEFAULT_MAX_INPUT_TOKENS` | OPTIONAL | `6000` | Max input tokens |
| `AI_DEFAULT_MAX_OUTPUT_TOKENS` | OPTIONAL | `1200` | Max output tokens |
| `AI_REQUEST_TIMEOUT_SECONDS` | OPTIONAL | `90` | AI request timeout |

## WhatsApp Integration

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `WHATSAPP_ENABLED` | OPTIONAL | `false` | Enable WhatsApp reminders |
| `WHATSAPP_PHONE_NUMBER_ID` | SECRET | — | Meta phone number ID |
| `WHATSAPP_ACCESS_TOKEN` | SECRET | — | Meta access token |
| `WHATSAPP_TEMPLATE_NAME` | SECRET | — | Template name |
| `WHATSAPP_TEMPLATE_LANGUAGE` | OPTIONAL | `en` | Template language |
| `REMINDER_CRON_TOKEN` | SECRET | — | Shared secret for cron endpoint |

## Legal Data Operations

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `LEGAL_DATA_IMPORT_ROOT` | REQUIRED | `./data/legal-imports` | Legal data import path |
| `LEGAL_DATA_MAX_MANIFEST_MB` | OPTIONAL | `50` | Max manifest size |
| `LEGAL_DATA_STALE_SWEEP_MINUTES` | OPTIONAL | `60` | Staleness sweep interval |

## Search

| Variable | Level | Default | Description |
|----------|-------|---------|-------------|
| `SEARCH_LOCAL_EMBEDDING_MODEL_PATH` | OPTIONAL | — | Local embedding model path |

## Production Secrets Checklist

Before deploying to production, ensure:

- [ ] `DATABASE_URL` uses PostgreSQL with strong password
- [ ] `SECURITY_ENFORCE_AUTH=true`
- [ ] `SECURITY_COOKIE_SECURE=true`
- [ ] `SECURITY_AUDIT_HMAC_KEY` is set (32+ random chars)
- [ ] `SECURITY_PRIVACY_HASH_KEY` is set (32+ random chars)
- [ ] `SECURITY_BOOTSTRAP_SECRET` is set for initial setup, then removed
- [ ] `FRONTEND_ORIGINS` uses HTTPS
- [ ] All `STORAGE_S3_*` secrets are set when using S3
- [ ] `RATE_LIMIT_BACKEND=redis` with valid `RATE_LIMIT_REDIS_URL`
- [ ] `API_DOCS_ENABLED=false`
- [ ] `DEBUG=false`
- [ ] AI secrets are set only if AI is enabled
