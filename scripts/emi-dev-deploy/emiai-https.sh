#!/usr/bin/env bash
# Run as root (sudo). Puts HTTPS in front of the production Open WebUI (127.0.0.1:3000)
# for emiai.emicool.com using a self-signed certificate. Does NOT touch the container
# and does NOT edit existing nginx sites (ollama-https keeps serving 10.150.12.12:443).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 2; }
HOST=emiai.emicool.com
CRT=/etc/nginx/ssl/emiai.crt; KEY=/etc/nginx/ssl/emiai.key
SITE=/etc/nginx/sites-available/emiai-https

# 1. certificate (2 years, with SAN - browsers ignore CN-only certs)
if [[ ! -f $CRT ]]; then
  openssl req -x509 -nodes -newkey rsa:2048 -sha256 -days 730 \
    -keyout "$KEY" -out "$CRT" -subj "/CN=$HOST/O=EMI-AI" \
    -addext "subjectAltName=DNS:$HOST"
  chmod 600 "$KEY"; chmod 644 "$CRT"
fi

# 2. nginx site (new file only)
[[ -e $SITE ]] && { echo "$SITE exists; refusing to overwrite." >&2; exit 1; }
cat > "$SITE" <<CONF
server {
    listen 80;
    server_name $HOST;
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl http2;
    server_name $HOST;

    ssl_certificate     $CRT;
    ssl_certificate_key $KEY;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 100m;          # file / knowledge uploads

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header Upgrade \$http_upgrade;      # WebSockets
        proxy_set_header Connection "upgrade";
        proxy_buffering off;                          # streamed chat replies
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }
}
CONF
ln -s "$SITE" /etc/nginx/sites-enabled/emiai-https

# 3. test, then reload only if the whole config is valid; undo on failure
if nginx -t; then systemctl reload nginx; echo "Reloaded."
else rm -f /etc/nginx/sites-enabled/emiai-https; echo "nginx -t failed; site disabled, nothing reloaded." >&2; exit 1; fi
echo "Certificate to install on client PCs: $CRT"
