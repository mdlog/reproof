# The Reproof landing page: static files served by Caddy, published through a Cloudflare tunnel.
FROM cloudflare/cloudflared:2026.12.0 AS cloudflared

FROM caddy:2-alpine
COPY --from=cloudflared /usr/local/bin/cloudflared /usr/local/bin/cloudflared
COPY Caddyfile /etc/caddy/Caddyfile
COPY start.sh /usr/local/bin/start.sh
COPY site /srv
EXPOSE 8080
CMD ["/bin/sh", "/usr/local/bin/start.sh"]
