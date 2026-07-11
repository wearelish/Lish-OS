# Deployment Guide

## Production Checklist

Before deploying to production, make sure you have:

- [ ] Changed all default passwords in `.env`
- [ ] Set `APP_ENV=production`
- [ ] Set `LOG_LEVEL=WARNING` (or `INFO` at most)
- [ ] Configured a real domain name in the Nginx virtual host
- [ ] Added TLS certificates (see below)
- [ ] Set `CORS_ORIGINS` to your actual frontend domain
- [ ] Set up regular PostgreSQL backups
- [ ] Configured a log aggregation pipeline (e.g., Loki, CloudWatch)

## TLS / HTTPS

The included Nginx config listens on port 80 only. For production, add a TLS block to `docker/nginx/conf.d/lishos.conf`:

```nginx
server {
    listen 443 ssl http2;
    server_name yourdomain.com;

    ssl_certificate     /etc/nginx/ssl/fullchain.pem;
    ssl_certificate_key /etc/nginx/ssl/privkey.pem;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;

    # ... rest of location blocks
}

# Redirect HTTP → HTTPS
server {
    listen 80;
    server_name yourdomain.com;
    return 301 https://$host$request_uri;
}
```

Mount your certificate files as a Docker volume:

```yaml
volumes:
  - ./secrets/ssl:/etc/nginx/ssl:ro
```

## Environment Variables

| Variable           | Production value              |
|--------------------|-------------------------------|
| `APP_ENV`          | `production`                  |
| `LOG_LEVEL`        | `WARNING`                     |
| `BACKEND_WORKERS`  | Number of CPU cores × 2       |
| `POSTGRES_PASSWORD`| Strong random string          |
| `REDIS_PASSWORD`   | Strong random string          |

## Scaling

The backend is stateless and can be scaled horizontally:

```yaml
backend:
  deploy:
    replicas: 3
```

Redis is used for shared cache state, ensuring all replicas stay in sync.

## Backups

### PostgreSQL

```bash
# Dump
docker compose exec postgres pg_dump -U lishos lishos > backup_$(date +%Y%m%d).sql

# Restore
docker compose exec -T postgres psql -U lishos lishos < backup_20240101.sql
```

### Volumes

```bash
docker run --rm \
  -v lishos_postgres-data:/data \
  -v $(pwd)/backups:/backups \
  alpine tar czf /backups/postgres-data-$(date +%Y%m%d).tar.gz /data
```
