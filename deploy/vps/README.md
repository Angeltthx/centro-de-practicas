# Prueba de humo en un VPS

Pregunta que responde: ¿LinkedIn y Magneto aceptan iniciar sesión y postular desde la IP de un servidor?

1. Crear un VPS Ubuntu 24.04, 2 vCPU / 4 GB, región cercana a Colombia, con la llave `~/.ssh/centro_vps.pub`.
2. En el PC: `.venv\Scripts\python -m deploy.vps.paquete <carpeta>` → `centro.tgz` (código + perfil + CV + copia de la base + clave de DeepSeek).
3. `scp -i ~/.ssh/centro_vps centro.tgz deploy/vps/setup.sh root@IP:/root/` y `ssh -i ~/.ssh/centro_vps root@IP "bash /root/setup.sh"`.
4. Ver la pantalla del servidor: `ssh -i ~/.ssh/centro_vps -L 6080:127.0.0.1:6080 root@IP` y abrir
   http://localhost:6080/vnc.html (noVNC solo escucha en el servidor; sin túnel no se ve desde internet).
5. En el servidor, como `centro`, con `DISPLAY=:99`: `python -m deploy.vps.prueba ip | conectar linkedin | conectar magneto | estado | postular <id>`.
6. Resultados en `data/logs/prueba_vps.jsonl`. Las vacantes enviadas desde el servidor se marcan a mano en la base del PC
   para que el piloto local no las repita.

# Servidor para varias cuentas (fase 5)

1. Hacer lo de arriba hasta `setup.sh` (Chrome, pantalla virtual y la app quedan instalados).
2. Apuntar un dominio (registro A) a la IP del VPS.
3. `ssh -i ~/.ssh/centro_vps root@IP "bash /home/centro/app/deploy/vps/servidor.sh practicas.midominio.com"`.
   Instala Caddy (HTTPS automático), deja el panel como servicio (`centro-panel`, se reinicia solo) y abre en el
   firewall solo SSH, 80 y 443. El programa escucha en 127.0.0.1:8765: desde internet solo se llega por Caddy.
4. Abrir `https://practicas.midominio.com` y crear la primera cuenta (queda de administrador).
5. Conectar en esa cuenta el Gmail (los correos de recuperar contraseña y avisos de ingreso salen de ahí) y DeepSeek
   (su clave se comparte con las demás cuentas, con límite diario por cuenta que se cambia en Administrar cuentas).
6. Respaldo: cada día a las 3:10 a. m. en `data/respaldos/` (guarda 7 días). Bajarlo al PC de vez en cuando:
   `scp -r -i ~/.ssh/centro_vps root@IP:/home/centro/app/data/respaldos ./respaldos-vps`.

Ver qué pasa: `journalctl -u centro-panel -f` y `/var/log/caddy/centro.log`.
