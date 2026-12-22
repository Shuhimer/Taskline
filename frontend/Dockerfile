FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi \
    && npm ci
COPY . .
RUN npm run build

FROM nginx:1.28-alpine
# The entrypoint writes conf.d/default.conf from this template and replaces only the DNS server address.
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 NGINX_ENVSUBST_FILTER=^NGINX_LOCAL_RESOLVERS$
COPY --chmod=644 nginx.conf /etc/nginx/templates/default.conf.template
COPY --chmod=644 security-headers.inc csp.inc /etc/nginx/
COPY --from=build /app/dist /usr/share/nginx/html
