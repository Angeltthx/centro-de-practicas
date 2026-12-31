#!/usr/bin/env bash
# Prueba del Centro en un VPS (Ubuntu 24.04). Se corre como root una sola vez, después de subir /root/centro.tgz.
# Deja: Google Chrome, la app en /home/centro/app, una pantalla virtual (:99) y un visor web (noVNC) que SOLO
# escucha en el propio servidor: se ve desde el PC con un túnel SSH, nunca queda abierto a internet.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update -q
apt-get install -y -q python3-venv python3-pip xvfb fluxbox x11vnc novnc websockify \
  fonts-noto-core fonts-noto-color-emoji wget curl ca-certificates ufw locales
locale-gen es_CO.UTF-8 >/dev/null || true
timedatectl set-timezone America/Bogota || true

if ! command -v google-chrome >/dev/null; then
  wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  apt-get install -y -q /tmp/chrome.deb
fi

id centro >/dev/null 2>&1 || useradd -m -s /bin/bash centro
APP=/home/centro/app
mkdir -p "$APP"
tar -xzf /root/centro.tgz -C "$APP"
chown -R centro:centro /home/centro
chmod 600 "$APP/data/secretos.json" 2>/dev/null || true

sudo -u centro bash -c "cd $APP && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt \
  && .venv/bin/python -m playwright install chromium"
"$APP/.venv/bin/python" -m playwright install-deps chromium >/dev/null

# Pantalla virtual + escritorio mínimo + VNC y noVNC solo en localhost
cat >/etc/systemd/system/centro-xvfb.service <<'EOF'
[Unit]
Description=Pantalla virtual :99
[Service]
User=centro
ExecStart=/usr/bin/Xvfb :99 -screen 0 1366x900x24 -nolisten tcp
Restart=always
[Install]
WantedBy=multi-user.target
EOF
cat >/etc/systemd/system/centro-wm.service <<'EOF'
[Unit]
Description=Escritorio mínimo
After=centro-xvfb.service
Requires=centro-xvfb.service
[Service]
User=centro
Environment=DISPLAY=:99
ExecStart=/usr/bin/fluxbox
Restart=always
[Install]
WantedBy=multi-user.target
EOF
cat >/etc/systemd/system/centro-vnc.service <<'EOF'
[Unit]
Description=VNC de la pantalla :99 (solo localhost)
After=centro-xvfb.service
Requires=centro-xvfb.service
[Service]
User=centro
ExecStart=/usr/bin/x11vnc -display :99 -localhost -nopw -forever -shared -quiet
Restart=always
[Install]
WantedBy=multi-user.target
EOF
cat >/etc/systemd/system/centro-novnc.service <<'EOF'
[Unit]
Description=noVNC en 127.0.0.1:6080 (se ve por túnel SSH)
After=centro-vnc.service
[Service]
User=centro
ExecStart=/usr/bin/websockify --web /usr/share/novnc 127.0.0.1:6080 127.0.0.1:5900
Restart=always
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now centro-xvfb centro-wm centro-vnc centro-novnc

ufw allow OpenSSH >/dev/null
ufw --force enable >/dev/null

echo "LISTO. Chrome: $(google-chrome --version)"
