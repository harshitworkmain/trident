#!/bin/bash
# Installs or updates Trident on an Ubuntu server. Safe to run again: data and passwords are kept.
set -euo pipefail
cd "$HOME"; mkdir -p trident-server; cd trident-server

if [ ! -f .env ]; then
  read -rp "DuckDNS name (only the part before .duckdns.org): " NAME
  read -rp "DuckDNS token: " TOKEN
  NAME=${NAME%%.duckdns.org*}
  umask 077
  cat > .env <<ENV
DUCK_NAME=$NAME
DUCK_TOKEN=$TOKEN
TRIDENT_DOMAIN=$NAME.duckdns.org
TRIDENT_JWT_SECRET=$(openssl rand -hex 32)
TRIDENT_ADMIN_PASSWORD=$(openssl rand -hex 8)
ENV
  umask 022
fi
source .env

echo "== 1/5 Pointing $TRIDENT_DOMAIN at this server"
cat > duck.sh <<'DUCK'
#!/bin/bash
source "$(dirname "$0")/.env"
curl -fsS --retry 10 --retry-delay 5 --retry-all-errors "https://www.duckdns.org/update?domains=$DUCK_NAME&token=$DUCK_TOKEN&ip="
DUCK
chmod 700 duck.sh
[ "$(./duck.sh)" = "OK" ] || { echo "DuckDNS refused the name or token. Run: rm ~/trident-server/.env  and start again."; exit 1; }
(crontab -l 2>/dev/null | grep -v duck.sh || true; echo "@reboot $PWD/duck.sh"; echo "*/10 * * * * $PWD/duck.sh") | crontab -

echo "== 2/5 Installing Docker and Git"
if [ ! -f /swapfile ]; then
  sudo fallocate -l 2G /swapfile; sudo chmod 600 /swapfile; sudo mkswap /swapfile >/dev/null; sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-v2 docker-buildx git git-lfs cron >/dev/null

echo "== 3/5 Downloading Trident and its models (about 600 MB)"
git lfs install --skip-repo >/dev/null
if [ -d trident ]; then git -C trident pull --ff-only; git -C trident lfs pull
else git clone --depth 1 https://github.com/harshitworkmain/trident trident; fi

# The repository's image lacks libgomp, which the weather model needs.
sed 's/^WORKDIR \/code/&\nRUN apt-get update \&\& apt-get install -y --no-install-recommends libgomp1 \&\& rm -rf \/var\/lib\/apt\/lists\/*/' trident/Dockerfile > Dockerfile

cat > docker-compose.yml <<'YML'
name: trident
services:
  api:
    build: {context: ./trident, dockerfile: ../Dockerfile}
    image: trident-api
    restart: unless-stopped
    environment:
      TRIDENT_ENV: development          # keeps the Demo control page; production would hide it
      TRIDENT_SEED_DEMO_USERS: "false"  # never create the accounts with the public demo password
      TRIDENT_JWT_SECRET: ${TRIDENT_JWT_SECRET}
      TRIDENT_ADMIN_PASSWORD: ${TRIDENT_ADMIN_PASSWORD}
      TRIDENT_PUBLIC_URL: https://${TRIDENT_DOMAIN}
      TRIDENT_CORS_ORIGINS: https://${TRIDENT_DOMAIN}
      FORWARDED_ALLOW_IPS: "*"          # safe: only Caddy can reach this container
    volumes: [db:/code/data/databases]
  caddy:
    image: caddy:2
    restart: unless-stopped
    depends_on: [api]
    ports: ["80:80", "443:443"]
    environment:
      TRIDENT_DOMAIN: ${TRIDENT_DOMAIN}
    volumes: ["./Caddyfile:/etc/caddy/Caddyfile:ro", "caddy:/data"]
volumes: {db: {}, caddy: {}}
YML
cat > Caddyfile <<'CADDY'
{$TRIDENT_DOMAIN} {
	encode zstd gzip
	@private path /metrics /api/docs /api/openapi.json
	respond @private 404
	reverse_proxy api:8000 {
		flush_interval -1
	}
}
CADDY

echo "== 4/5 Building (5 to 15 minutes)"
sudo docker compose build -q
sudo docker compose up -d --remove-orphans
sudo docker image prune -f >/dev/null

echo "== 5/5 Waiting for Trident"
for i in $(seq 60); do
  R=$(sudo docker compose exec -T api python -c "import urllib.request as u;print(u.urlopen('http://127.0.0.1:8000/readyz').read().decode())" 2>/dev/null || true)
  case "$R" in *'"wearable_ml":{"ok":true'*'"weather":{"ok":true'*) OK=1; break;; esac; sleep 5
done
[ "${OK:-}" ] && echo "Trident is running with all its models." || { echo "Trident started, but a model is not ready. Details:"; echo "$R" | head -c 1500; echo; sudo docker compose logs --tail 30 api; }
echo; echo "Site:     https://$TRIDENT_DOMAIN/login"; echo "User:     admin"; echo "Password: $TRIDENT_ADMIN_PASSWORD"
