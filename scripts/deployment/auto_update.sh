#!/bin/bash
# Keeps the live server on the newest version of main whose GitHub tests passed.
# Works on a server that was set up with ~/trident-server (docker compose, SQLite).
#
#   bash auto_update.sh install         start automatic updates (checks GitHub every 3 minutes)
#   bash ~/trident-server/update.sh status    what is running, and the last log lines
#   bash ~/trident-server/update.sh undo      go back to the version before; the next push updates again
#   bash ~/trident-server/update.sh off       stop automatic updates ("install" starts them again)
#
# An update that does not build or does not start is dropped: the old version and its data come back.
# "install" copies this file to the server, so a change to it takes effect after "install" is run again.
set -uo pipefail
SELF=$(readlink -f "$0")
BASE=$HOME/trident-server; STATE=$BASE/auto-update; REPO=$BASE/trident
API=${TRIDENT_GITHUB_API:-https://api.github.com/repos/harshitworkmain/trident}
DB=/code/data/databases
cd "$BASE" || { echo "~/trident-server not found: install Trident first."; exit 1; }
mkdir -p "$STATE"

log() { echo "$(date '+%F %T') $*" | tee -a "$STATE/log"; }
say_once() { [ "$(get said)" = "$*" ] || { put said "$*"; log "$*"; }; }    # no repeat every 3 minutes
get() { cat "$STATE/$1" 2>/dev/null || true; }
put() { echo "$2" > "$STATE/$1"; }
dc() { sudo docker compose "$@"; }

# Runs a shell command on the database folder while the site is stopped.
on_db() { dc run --rm --no-deps -T --entrypoint sh api -c "cd $DB && $1" </dev/null; }

healthy() {     # the database, the wearable models and the weather model must be ready within 5 minutes
  for _ in $(seq 60); do
    dc exec -T api python -c "
import json, sys, urllib.request as u
r = json.load(u.urlopen('http://127.0.0.1:8000/readyz', timeout=10))
c = r['checks']; w = c['weather']
sys.exit(not (r['ready'] and c['wearable_ml']['ok'] and (w['ok'] or w.get('loaded'))))" </dev/null >/dev/null 2>&1 && return 0
    sleep 5
  done
  return 1
}

# Tags the image that is running now as trident-api:rollback. Without a tag, Docker drops it on the next build.
keep_running() {
  local id; id=$(sudo docker inspect -f '{{.Image}}' "$(dc ps -aq api)" 2>/dev/null)
  sudo docker tag "$id" trident-api:rollback 2>/dev/null || sudo docker tag trident-api trident-api:rollback
}
back_to_running() { sudo docker tag trident-api:rollback trident-api; start_api; }

start_api() { dc up -d --no-deps api </dev/null >>"$STATE/build.log" 2>&1; }

tests_result() {    # success, waiting, or failed, for the "tests" job of a commit
  curl -fsS -m 20 "$API/commits/$1/check-runs?check_name=tests" 2>/dev/null | python3 -c "
import json, sys
runs = [r for r in json.load(sys.stdin)['check_runs'] if r['app']['slug'] == 'github-actions']
r = max(runs, key=lambda r: r['id'], default=None)
print('waiting' if r is None or r['status'] != 'completed' else 'success' if r['conclusion'] == 'success' else 'failed')" 2>/dev/null || echo waiting
}

build() {
  local free; free=$(df --output=avail -m "$BASE" | tail -1)
  [ "$free" -gt 4000 ] || sudo docker builder prune -af >/dev/null 2>&1
  echo "$1" > "$REPO/live-version.txt"
  cp "$REPO/Dockerfile" Dockerfile
  # The weather model needs libgomp, which the slim Python image lacks.
  grep -q libgomp Dockerfile || sed -i 's/^WORKDIR \/code/&\nRUN apt-get update \&\& apt-get install -y --no-install-recommends libgomp1 \&\& rm -rf \/var\/lib\/apt\/lists\/*/' Dockerfile
  echo 'COPY live-version.txt /code/src/frontend/web/dist/version.txt' >> Dockerfile
  dc build api </dev/null >"$STATE/build.log" 2>&1
}

update() {
  local new cur tries
  new=$(git -C "$REPO" ls-remote origin refs/heads/main 2>/dev/null | cut -f1); cur=$(get deployed)
  [ -n "$new" ] || { say_once "GitHub could not be reached"; return; }
  [ "$new" != "$cur" ] && [ "$new" != "$(get skip)" ] || return 0
  case $(tests_result "$new") in
    waiting) say_once "${new:0:7}: waiting for GitHub's tests"; return;;
    failed)  say_once "${new:0:7}: tests failed on GitHub, the site stays on ${cur:0:7}"; return;;
  esac

  log "${new:0:7}: tests passed, updating from ${cur:0:7}"
  git -C "$REPO" fetch -q origin main && git -C "$REPO" reset -q --hard "$new" \
    || { say_once "${new:0:7}: download failed, trying again at the next check"; return; }
  keep_running
  if ! build "$new"; then
    [ "$(get tried)" = "$new" ] && tries=$(($(get tries) + 1)) || tries=1
    put tried "$new"; put tries "$tries"
    log "${new:0:7}: build failed (try $tries of 3), the site stays on ${cur:0:7}. Details: $STATE/build.log"
    [ "$tries" -lt 3 ] || { put skip "$new"; log "${new:0:7}: given up. Push a fix to try again."; }
    return
  fi

  dc stop api </dev/null >/dev/null 2>&1
  if ! on_db 'rm -rf .before-update && mkdir .before-update && find . -maxdepth 1 -type f -exec cp -p {} .before-update/ \;' >>"$STATE/build.log" 2>&1; then
    back_to_running
    say_once "${new:0:7}: the database could not be copied, the site stays on ${cur:0:7}"; return
  fi
  start_api
  if healthy; then
    sudo docker tag trident-api:rollback trident-api:previous
    put previous "$cur"; put deployed "$new"; put said ""
    log "${new:0:7}: live"
  else
    log "${new:0:7}: did not start properly, going back to ${cur:0:7}"
    dc logs --tail 80 api >"$STATE/failed.log" 2>&1
    dc stop api </dev/null >/dev/null 2>&1
    on_db 'find . -maxdepth 1 -type f -delete && cp -p .before-update/* .' >>"$STATE/build.log" 2>&1
    back_to_running
    put skip "$new"
    healthy && log "${cur:0:7}: live again. Details of the failure: $STATE/failed.log" \
      || log "${cur:0:7}: NOT healthy after going back, please check the server"
  fi
  sudo docker image prune -f >/dev/null 2>&1
  sudo docker builder prune -f --filter until=168h >/dev/null 2>&1
  tail -n 500 "$STATE/log" > "$STATE/log.tmp" && mv "$STATE/log.tmp" "$STATE/log"
}

undo() {
  local cur prev
  cur=$(get deployed); prev=$(get previous)
  [ -n "$prev" ] && sudo docker image inspect trident-api:previous >/dev/null 2>&1 \
    || { echo "There is no earlier version to go back to."; return 1; }
  keep_running
  log "Undo: ${cur:0:7} back to ${prev:0:7}"
  put skip "$(git -C "$REPO" ls-remote origin refs/heads/main 2>/dev/null | cut -f1)"    # nothing until the next push
  [ -n "$(get skip)" ] || put skip "$cur"
  sudo docker tag trident-api:previous trident-api; start_api
  if healthy; then
    put deployed "$prev"; rm -f "$STATE/previous"
    log "${prev:0:7}: live. ${cur:0:7} will not be installed again; the next push will."
  else
    back_to_running; healthy
    log "${prev:0:7} does not start with today's database, so ${cur:0:7} stays. Undo the commit on GitHub (Revert) instead."
    return 1
  fi
}

case ${1:-check} in
  check|undo)
    exec 9>"$STATE/lock"
    if [ "${1:-check}" = undo ]; then flock 9; undo; else flock -n 9 && update; fi;;
  install)
    [ "$SELF" = "$BASE/update.sh" ] || cp "$SELF" "$BASE/update.sh"
    [ -n "$(get deployed)" ] || put deployed "$(git -C "$REPO" rev-parse HEAD)"
    { crontab -l 2>/dev/null | grep -v trident-server/update.sh; echo "*/3 * * * * bash $BASE/update.sh >/dev/null 2>&1"; } | crontab -
    echo "Automatic updates are on. Trident checks GitHub every 3 minutes.";;
  off)
    crontab -l 2>/dev/null | grep -v trident-server/update.sh | crontab -
    echo "Automatic updates are off.";;
  status)
    crontab -l 2>/dev/null | grep -q trident-server/update.sh && echo "Automatic updates: on" || echo "Automatic updates: off"
    echo "Live version: $(get deployed)"; tail -n 12 "$STATE/log" 2>/dev/null;;
  *) sed -n '2,12p' "$SELF";;
esac
