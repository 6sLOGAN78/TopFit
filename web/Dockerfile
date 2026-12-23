# syntax=docker/dockerfile:1
# Node is pinned to an exact patched version (>= 24.24.0, 2026-12 TLS, HTTP/2 and crypto fixes);
# keep in sync with web/.nvmrc. Do not use a floating node:24 tag.
FROM node:24.24.0-trixie-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM deps AS builder
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
# API_PROXY_TARGET intentionally unset: production routes /api via Caddy.
# Public browser DSN, inlined at build time. Empty (the default) keeps Sentry inactive.
ARG NEXT_PUBLIC_SENTRY_DSN=""
ENV NEXT_PUBLIC_SENTRY_DSN=$NEXT_PUBLIC_SENTRY_DSN
RUN npm run build

FROM node:24.24.0-trixie-slim AS runner
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./.next/static
COPY --from=builder --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
