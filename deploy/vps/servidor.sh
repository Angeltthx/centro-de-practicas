#!/usr/bin/env bash
# Deja el panel en internet con HTTPS, para varias cuentas. Se corre como root DESPUÉS de setup.sh (que instala
# Chrome, la pantalla virtual y la app en /home/centro/app).
#   bash servidor.sh practicas.midominio.com
# Antes: el dominio (registro A) debe apuntar a la IP del VPS, si no Caddy no consigue el certificado.
set -euo pipefail
DOMINIO="${1:?Uso: bash servidor.sh <dominio>}"
APP=/home/centro/app

# Caddy: HTTPS automático (Let's Encrypt) y renovación sola
if ! command -v caddy >/dev/null; then
  apt-get install -y -q debian-keyring debian-archive-keyring apt-transport-https gnupg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' >/etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q && apt-get install -y -q caddy
fi
sed "s/__DOMINIO__/$DOMINIO/" "$APP/deploy/vps/Caddyfile" >/etc/caddy/Caddyfile
systemctl reload caddy || systemctl restart caddy

# Ajustes del programa en el servidor: cookie solo por HTTPS y la dirección pública para los enlaces de los correos
touch "$APP/.env"
grep -q '^COOKIE_SECURE=' "$APP/.env" || echo "COOKIE_SECURE=true" >>"$APP/.env"
grep -q '^URL_PUBLICA=' "$APP/.env" || echo "URL_PUBLICA=https://$DOMINIO" >>"$APP/.env"
chown centro:centro "$APP/.env" && chmod 600 "$APP/.env"

cp "$APP/deploy/vps/centro-panel.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now centro-panel

# Solo SSH y la web; el programa escucha en 127.0.0.1 y únicamente Caddy le habla
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
echo "Listo: https://$DOMINIO  (la primera cuenta que se cree queda de administrador)"
