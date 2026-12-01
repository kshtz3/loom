FROM node:22-alpine AS builder
WORKDIR /app
COPY loom-console/package.json loom-console/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY loom-console ./
RUN npm run build

FROM nginx:1.27-alpine
ENV PORT=8080 LOOM_API_UPSTREAM=http://loom-api:8000 LOOM_DNS_RESOLVER=127.0.0.11
COPY loom-console/docker/nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=builder /app/dist /usr/share/nginx/html
EXPOSE 8080
