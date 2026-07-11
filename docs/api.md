# API Reference

Interactive documentation is available when the stack is running:

| URL                        | Format      |
|----------------------------|-------------|
| http://localhost/api/docs  | Swagger UI  |
| http://localhost/api/redoc | ReDoc       |
| http://localhost/api/openapi.json | Raw OpenAPI schema |

## Base URL

```
http://localhost/api
```

## Versioning

All endpoints are versioned under `/v1`. Future breaking changes will be introduced under `/v2`.

---

## System Endpoints

### GET /api/v1/health

Returns the current health status of the API and its dependencies.

**Response `200 OK`**

```json
{
  "status": "healthy",
  "version": "0.1.0",
  "environment": "production",
  "services": {
    "database": "healthy",
    "cache": "healthy"
  }
}
```

**Status values**

| Value      | Meaning                                      |
|------------|----------------------------------------------|
| `healthy`  | All dependencies are reachable               |
| `degraded` | One or more dependencies are unreachable     |

---

## Error Format

All error responses follow the FastAPI default format:

```json
{
  "detail": "Human-readable error message"
}
```

HTTP status codes follow standard semantics (400 Bad Request, 404 Not Found, 422 Unprocessable Entity, 500 Internal Server Error).
