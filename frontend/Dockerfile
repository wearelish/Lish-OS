# ============================================================
# Lish OS — Frontend Dockerfile
# Multi-stage build: deps → builder → production
# Leverages Next.js `output: "standalone"` for a minimal image
# ============================================================

# ── Stage 1: deps — install node_modules ─────────────────────
FROM node:22-alpine AS deps

RUN apk add --no-cache libc6-compat

WORKDIR /app

# Copy package manifests and install dependencies
COPY package.json package-lock.json* ./
RUN npm ci --ignore-scripts


# ── Stage 2: builder — compile the Next.js app ────────────────
FROM node:22-alpine AS builder

WORKDIR /app

# Copy deps from previous stage
COPY --from=deps /app/node_modules ./node_modules

# Copy full source
COPY . .

# Build-time environment (Next.js bakes NEXT_PUBLIC_* at build time)
ARG NEXT_PUBLIC_APP_NAME="Lish OS"
ARG NEXT_PUBLIC_API_BASE_URL=/api

ENV NEXT_PUBLIC_APP_NAME=$NEXT_PUBLIC_APP_NAME \
    NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL \
    NEXT_TELEMETRY_DISABLED=1 \
    NODE_ENV=production

RUN npm run build


# ── Stage 3: production — minimal runtime image ───────────────
FROM node:22-alpine AS production

RUN apk add --no-cache curl

# Create non-root user
RUN addgroup --system --gid 1001 nodejs \
    && adduser --system --uid 1001 nextjs

WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

# Copy only the standalone output and required static assets
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs

EXPOSE 3000

HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD curl -f http://localhost:3000 || exit 1

CMD ["node", "server.js"]
