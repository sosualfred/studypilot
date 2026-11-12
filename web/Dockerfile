# Build from the repo root, since the pnpm workspace needs packages/api-client:
#   docker build -f web/Dockerfile .
# web/Dockerfile.dockerignore keeps .env, backend and node_modules out of the context.
FROM node:24-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5 AS build
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
WORKDIR /repo
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY web/package.json web/
COPY packages/api-client/package.json packages/api-client/
RUN pnpm install --frozen-lockfile
COPY packages/api-client packages/api-client
COPY web web
RUN pnpm --filter web build

# Runs as UID 101 on port 8080. Works with a read-only root and tmpfs at /tmp and /var/cache/nginx.
FROM nginxinc/nginx-unprivileged:1.30-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/web/dist /usr/share/nginx/html
