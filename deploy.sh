#!/usr/bin/env bash
#
# Deploy the Sericulture MIS to the APP SERVER (192.168.18.193).
# Run ON that server, from /opt/sericulture/app.
#
#   ./deploy.sh            deploy the current master
#   ./deploy.sh --yes      same, but do not stop to ask about a migration (needed when
#                          running over `ssh host ./deploy.sh`, where there is no terminal)
#   ./deploy.sh --offline  the SDC server has NO internet: take the code from a git bundle
#                          and the images from tars, both staged in ~/deploy-staging by
#                          ship.sh on the laptop. Composes with --yes.
#   ./deploy.sh --rollback go back to the previously deployed images
#
# Why --offline exists: this server cannot reach github.com, Docker Hub, PyPI or npm, so
# exactly two of the five steps below cannot work as written — step 3 (`git pull`) and
# step 4 (`--build`). Everything else — the backup, the log archive, the :previous tagging,
# the health check and the rollback path — works offline already and must NOT be skipped
# just because the transport changed. So --offline swaps those two steps and nothing else.
#
# There is no staging environment, so every deploy is a production deploy. The whole
# point of this script is that the two safety steps — back up the database, and tag the
# running images so they can be put back — happen every time and are not left to memory.
#
# What it CANNOT undo: an Alembic migration that has already altered the schema. Rolling
# the images back does not roll the schema back. That is why the database dump in step 1
# exists, and why the rule is to rehearse any new migration against a local restore of
# production's SCHEMA before deploying it. See DEPLOY.md Part 10.
set -euo pipefail

# Which compose file? Ask the running container rather than assuming. The stack on the
# SDC server was brought up from docker-compose.deploy.yml (the IP-only, HTTP-only interim
# file), NOT docker-compose.prod.yml. Hardcoding the wrong one does not fail loudly -- it
# builds a SECOND, parallel stack and collides on port 80.
COMPOSE_FILE="$(docker inspect seri-backend   --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}' 2>/dev/null || true)"
if [[ -n "$COMPOSE_FILE" && -f "$COMPOSE_FILE" ]]; then
  :                                    # running stack tells us definitively
elif [[ -f docker-compose.deploy.yml ]]; then
  COMPOSE_FILE="docker-compose.deploy.yml"
elif [[ -f docker-compose.prod.yml ]]; then
  COMPOSE_FILE="docker-compose.prod.yml"
else
  COMPOSE_FILE=""
fi
COMPOSE="docker compose -f ${COMPOSE_FILE}"
DB_HOST="192.168.18.194"
DB_NAME="sericulture_mis"
DB_USER="seri_app"
BACKUP_DIR="${HOME}/backups"
LOG_DIR="${HOME}/logs"
STAGING_DIR="${HOME}/deploy-staging"   # where ship.sh drops the bundle and the image tars
IMAGES=(seri-backend seri-frontend)

log() { printf '\n\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\n\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[[ -n "$COMPOSE_FILE" ]] || die "no compose file here -- run this from /opt/sericulture/app"
log "Using compose file: ${COMPOSE_FILE}"

ASSUME_YES=0
OFFLINE=0
for arg in "$@"; do
  [[ "$arg" == "--yes"     ]] && ASSUME_YES=1
  [[ "$arg" == "--offline" ]] && OFFLINE=1
done
# An `if` rather than `[[ ]] && log ...`: the one-liner form leaves the script's exit
# status at 1 whenever OFFLINE is 0, which is a trap waiting for the next person who moves
# it to the end of a function under `set -e`.
if [[ "$OFFLINE" -eq 1 ]]; then
  log "Offline mode: code from a git bundle, images from tars in ${STAGING_DIR}"
fi

# ---------------------------------------------------------------- rollback
if [[ "${1:-}" == "--rollback" ]]; then
  for img in "${IMAGES[@]}"; do
    docker image inspect "${img}:previous" >/dev/null 2>&1 \
      || die "no ${img}:previous image — nothing to roll back to"
  done
  log "Rolling back to the previous images"
  for img in "${IMAGES[@]}"; do
    docker tag "${img}:previous" "${img}:latest"
  done
  $COMPOSE up -d --no-build
  log "Rolled back. If the failed deploy included a migration, restore the matching dump from ${BACKUP_DIR} as well."
  exit 0
fi

# ---------------------------------------------------------------- 1. backup
log "1/5  Backing up the production database"
mkdir -p "$BACKUP_DIR"
STAMP="$(date +%F_%H%M%S)"
DUMP="${BACKUP_DIR}/pre-deploy_${STAMP}.dump"

# The password is read out of backend/.env.docker rather than prompted for: this script is
# normally run over SSH with no TTY, so an interactive pg_dump prompt would simply hang.
[[ -f backend/.env.docker ]] || die "backend/.env.docker not found — see DEPLOY.md Part 7"
DB_URL="$(grep -E '^DATABASE_URL=' backend/.env.docker | head -1 | cut -d= -f2-)"
[[ -n "$DB_URL" ]] || die "DATABASE_URL not set in backend/.env.docker"
# postgresql+psycopg://user:pass@host:5432/db  ->  pass
# Split on the LAST '@', not the first: a password containing '@' is legal and a naive
# match silently returns a truncated password, which then fails as a wrong-password error
# that looks nothing like the real cause.
_rest="${DB_URL#*://}"       # user:pass@host:5432/db
_userinfo="${_rest%@*}"      # user:pass          (strips from the last '@')
DB_PASS="${_userinfo#*:}"    # pass
[[ -n "$DB_PASS" && "$DB_PASS" != "$_userinfo" ]] \
  || die "could not read the database password out of DATABASE_URL in backend/.env.docker"

# Runs from the app server against the database server over the private network.
docker run --rm -e PGPASSWORD="$DB_PASS" -v "${BACKUP_DIR}:/backup" postgis/postgis:17-3.4 \
  pg_dump "postgresql://${DB_USER}@${DB_HOST}:5432/${DB_NAME}" -Fc \
  -f "/backup/pre-deploy_${STAMP}.dump"
[[ -s "$DUMP" ]] || die "backup file is empty — refusing to deploy without a usable backup"
log "     saved $(du -h "$DUMP" | cut -f1) to ${DUMP}"
echo "     copy this off the server — a backup only on the machine it protects is not a backup"

# ---------------------------------------------------------------- 1b. archive logs
# Docker keeps container logs with the container, and the rebuild below RECREATES the
# containers — so without this step every log line from the currently running version is
# destroyed. With no staging environment, those logs are the only record of what a user
# actually hit, so capture them before they are lost.
log "1b/5 Archiving the current containers' logs"
mkdir -p "$LOG_DIR"
LOGFILE="${LOG_DIR}/predeploy_${STAMP}.log"
if $COMPOSE ps --quiet 2>/dev/null | grep -q .; then
  $COMPOSE logs --no-color --timestamps > "$LOGFILE" 2>&1 || true
  if [[ -s "$LOGFILE" ]]; then
    log "     $(wc -l < "$LOGFILE") lines -> ${LOGFILE}"
  else
    rm -f "$LOGFILE"
    echo "     containers were running but produced no log output"
  fi
else
  echo "     nothing running yet (first deploy) — nothing to archive"
fi

# ---------------------------------------------------------------- 2. tag current
log "2/5  Tagging the running images as :previous"
for img in "${IMAGES[@]}"; do
  if docker image inspect "${img}:latest" >/dev/null 2>&1; then
    docker tag "${img}:latest" "${img}:previous"
    echo "     ${img}:latest -> ${img}:previous"
  else
    echo "     ${img}:latest not present (first deploy) — nothing to tag"
  fi
done

# ---------------------------------------------------------------- 3. pull code
log "3/5  Fetching the latest code"
BEFORE="$(git rev-parse --short HEAD)"
if [[ "$OFFLINE" -eq 1 ]]; then
  # A git bundle is a single file holding real commits, so the history stays honest and
  # `origin` keeps pointing at GitHub for whenever this box does get a network. Fetching
  # FROM the bundle rather than repointing the remote means no git config is mutated.
  BUNDLE="${STAGING_DIR}/update.bundle"
  [[ -f "$BUNDLE" ]] || die "no ${BUNDLE} — run ship.sh from the laptop first"
  git bundle verify "$BUNDLE" >/dev/null 2>&1 \
    || die "${BUNDLE} is not a valid bundle, or its base commit is missing from this repo"
  git fetch "$BUNDLE" master
  # --ff-only, never a merge commit: if this is not a fast-forward the server has diverged
  # and that needs a human, not an automatic merge on a production box.
  git merge --ff-only FETCH_HEAD \
    || die "not a fast-forward — the server's history has diverged from the bundle"
else
  git pull --ff-only
fi
AFTER="$(git rev-parse --short HEAD)"
echo "     ${BEFORE} -> ${AFTER}"
if git diff --name-only "${BEFORE}" "${AFTER}" | grep -q '^backend/alembic/versions/'; then
  echo
  echo "     *** This deploy contains an Alembic migration. ***"
  echo "     It will run automatically at backend startup and a code rollback will NOT undo it."
  if [[ "$ASSUME_YES" -eq 1 ]]; then
    echo "     --yes given: proceeding on the assumption it was tested locally."
  elif [[ ! -t 0 ]]; then
    # Over `ssh host ./deploy.sh` there is no TTY, so `read` gets EOF instantly and the
    # answer is empty -- which used to abort EVERY migration deploy with a message that
    # made it look like the operator had said no. Be explicit instead of silently failing.
    die "this deploy contains a migration and there is no terminal to confirm on.
       Test it locally first (DEPLOY.md Part 10), then re-run:  ./deploy.sh --yes"
  else
    read -r -p "     Have you already rehearsed it against a local restore of production's schema? [y/N] " ok
    [[ "$ok" == "y" || "$ok" == "Y" ]] || die "stopping — test the migration locally first (DEPLOY.md Part 10)"
  fi
fi

# ---------------------------------------------------------------- 4. build + start
log "4/5  Building and starting"
if [[ "$OFFLINE" -eq 1 ]]; then
  shopt -s nullglob
  TARS=("${STAGING_DIR}"/*.tar.gz)
  shopt -u nullglob
  if [[ "${#TARS[@]}" -eq 0 ]]; then
    # Not an error: ship.sh only rebuilds what changed, so a commit touching neither
    # backend/ nor frontend/ runtime code legitimately ships code with no new image.
    echo "     no image tars staged — the running images already match this commit"
  else
    for tar in "${TARS[@]}"; do
      echo "     loading $(basename "$tar") ($(du -h "$tar" | cut -f1))"
      gunzip -c "$tar" | docker load
    done
  fi
  # --no-build is NOT optional. The compose file still declares build: for both services,
  # so a bare `up -d` on this box tries to build, cannot reach PyPI/npm, and fails after
  # the images have already been swapped -- a confusing half-deployed state.
  $COMPOSE up -d --no-build
  # Delete the tars only now, after a successful start. Rollback needs :previous (tagged
  # in step 2), not these archives, and 300MB per deploy would accumulate. The bundle is
  # a few KB and is kept as a record of what was shipped.
  if [[ "${#TARS[@]}" -gt 0 ]]; then
    rm -f "${TARS[@]}"
    echo "     removed the staged image tars"
  fi
else
  $COMPOSE up -d --build
fi

# ---------------------------------------------------------------- 5. verify
log "5/5  Waiting for the backend to come up"
for i in $(seq 1 30); do
  # Try HTTPS first, then plain HTTP. The SDC stack is currently HTTP-only (no
  # certificate yet), so checking only HTTPS would time out and report failure on a
  # deploy that actually succeeded -- the worst kind of false alarm, because the
  # obvious next move is an unnecessary rollback.
  if curl -fsk https://localhost/api >/dev/null 2>&1; then
    log "Deployed. GET /api is responding (https)."
    curl -sk https://localhost/api; echo
    exit 0
  fi
  if curl -fs http://localhost/api >/dev/null 2>&1; then
    log "Deployed. GET /api is responding (http)."
    curl -s http://localhost/api; echo
    exit 0
  fi
  sleep 2
done

echo
$COMPOSE logs --tail=40 backend
die "backend did not respond within 60s — check the log above, then ./deploy.sh --rollback"
