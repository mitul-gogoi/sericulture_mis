#!/usr/bin/env bash
#
# Ship the current master to the APP SERVER (192.168.18.193), which has NO internet.
# Run this ON THE LAPTOP, from the repo root, with the VPN connected.
#
#   ./ship.sh              build what changed, stage it on the server, stop there
#   ./ship.sh --deploy     the same, then run deploy.sh --offline --yes over SSH
#   ./ship.sh --force-all  rebuild both images even if nothing under them changed
#
# Why this exists: the SDC app server cannot reach github.com, Docker Hub, PyPI or npm, so
# `git pull` and `docker compose up --build` both fail there. The workaround -- a git
# bundle for the code and `docker save` tars for the images -- was worked out by hand twice
# (Phase BP, Phase BR) before being written down here. It is eight commands with several
# traps in them, which is exactly the kind of thing that should not live in someone's memory.
#
# The two traps worth naming up front:
#   * BuildKit attaches provenance/SBOM attestations by default, which makes `docker save`
#     emit a manifest list that `docker load` can reject. Hence --provenance/--sbom=false.
#   * Git Bash rewrites any argument starting with '/' into a Windows path before the child
#     process sees it, which mangles container paths. Hence MSYS_NO_PATHCONV=1.
set -euo pipefail

SERVER="seri@192.168.18.193"
SERVER_IP="192.168.18.193"
APP_DIR="/opt/sericulture/app"
STAGING="deploy-staging"                 # under the server user's $HOME
OUT="$(mktemp -d)"                       # local scratch; removed on exit
trap 'rm -rf "$OUT"' EXIT

# NOTE: do NOT export MSYS_NO_PATHCONV globally here. Git Bash hands MSYS paths like
# /tmp/tmp.XXXX to git and scp and relies on conversion to turn them into Windows paths;
# disabling it everywhere makes `git bundle create /tmp/.../update.bundle` fail with
# "Unable to create ... .lock: No such file or directory". It is set inline, on only the
# docker calls that pass container-side paths.

log()  { printf '\n\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m    !\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

DO_DEPLOY=0
FORCE_ALL=0
for arg in "$@"; do
  case "$arg" in
    --deploy)    DO_DEPLOY=1 ;;
    --force-all) FORCE_ALL=1 ;;
    *) die "unknown option: $arg" ;;
  esac
done

# ---------------------------------------------------------------- 1. preflight
log "1/6  Preflight"

[[ -f deploy.sh && -d backend && -d frontend ]] || die "run this from the repo root"

# What ships must be what is on GitHub. A dirty tree or an unpushed commit means the
# server would end up running code that exists nowhere else -- which is invisible until
# someone tries to reproduce a bug from the repo and cannot.
[[ -z "$(git status --porcelain)" ]] || die "working tree is dirty — commit or stash first"
git rev-parse --verify origin/master >/dev/null 2>&1 || die "no origin/master"
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
[[ "$BRANCH" == "master" ]] || die "on branch '${BRANCH}' — the bundle below ships refs/heads/master, so check out master first"
LOCAL="$(git rev-parse HEAD)"
REMOTE="$(git rev-parse origin/master)"
[[ "$LOCAL" == "$REMOTE" ]] \
  || die "HEAD ($(git rev-parse --short HEAD)) != origin/master ($(git rev-parse --short origin/master)) — push first"
echo "     on master, tree clean, HEAD == origin/master ($(git rev-parse --short HEAD))"

# VPN. Fail here with a clear message rather than 40s into an scp.
if ! timeout 8 bash -c "cat < /dev/null > /dev/tcp/${SERVER_IP}/22" 2>/dev/null; then
  die "cannot reach ${SERVER_IP}:22 — is the VPN connected?"
fi
ssh -o BatchMode=yes -o ConnectTimeout=10 "$SERVER" true \
  || die "SSH to ${SERVER} failed (key auth not set up?)"
echo "     VPN up, SSH to ${SERVER} works"

# ---------------------------------------------------------------- 2. what changed
log "2/6  Working out what needs rebuilding"
DEPLOYED="$(ssh -o BatchMode=yes "$SERVER" "cd ${APP_DIR} && git rev-parse HEAD")"
DEPLOYED_SHORT="${DEPLOYED:0:7}"
HEAD_SHORT="$(git rev-parse --short HEAD)"
echo "     server is on ${DEPLOYED_SHORT}, laptop is on ${HEAD_SHORT}"

if [[ "$DEPLOYED" == "$LOCAL" ]]; then
  echo "     already up to date — nothing to ship"
  exit 0
fi
git cat-file -e "${DEPLOYED}^{commit}" 2>/dev/null \
  || die "the server's commit ${DEPLOYED_SHORT} is not in this repo — fetch, or the histories have diverged"

CHANGED="$(git diff --name-only "${DEPLOYED}" HEAD)"
echo "     $(echo "$CHANGED" | grep -c . ) file(s) changed across $(git rev-list --count "${DEPLOYED}"..HEAD) commit(s)"

BUILD_BACKEND=0
BUILD_FRONTEND=0
if echo "$CHANGED" | grep -q '^backend/'; then BUILD_BACKEND=1; fi
# Deliberately narrower than 'frontend/': a .d.ts is erased at compile time and e2e/ is
# excluded by .dockerignore, so neither reaches the Next.js runtime bundle. Skipping a
# needless frontend rebuild halves the work and ~150MB of transfer -- exactly what happened
# on the Phase BP deploy, whose only frontend files were openapi.d.ts and a Playwright spec.
if echo "$CHANGED" | grep -E '^frontend/' \
   | grep -vE '\.d\.ts$|^frontend/e2e/|^frontend/README' | grep -q .; then BUILD_FRONTEND=1; fi
if [[ "$FORCE_ALL" -eq 1 ]]; then BUILD_BACKEND=1; BUILD_FRONTEND=1; fi

echo "     backend  : $( [[ $BUILD_BACKEND  -eq 1 ]] && echo REBUILD || echo 'unchanged, skipping' )"
echo "     frontend : $( [[ $BUILD_FRONTEND -eq 1 ]] && echo REBUILD || echo 'unchanged, skipping' )"

if echo "$CHANGED" | grep -q '^backend/alembic/versions/'; then
  warn "this ships an Alembic migration — it runs at backend startup and a rollback will NOT undo it"
fi

# ---------------------------------------------------------------- 3. bundle the code
log "3/6  Bundling the code"
# Thin bundle: DEPLOYED..master only, so it records DEPLOYED as a prerequisite the server
# already has and carries just the new commits -- a few KB rather than the whole history.
# The range form is what puts refs/heads/master in the bundle, which is what deploy.sh's
# `git fetch <bundle> master` then asks for.
git bundle create "${OUT}/update.bundle" "${DEPLOYED}..master"
git bundle verify "${OUT}/update.bundle" >/dev/null || die "the bundle we just wrote does not verify"
echo "     update.bundle  $(du -h "${OUT}/update.bundle" | cut -f1)"

# ---------------------------------------------------------------- 4. build
BUILD_FLAGS=(--platform linux/amd64 --provenance=false --sbom=false)

if [[ "$BUILD_BACKEND" -eq 1 ]]; then
  log "4a/6 Building seri-backend (linux/amd64)"
  docker build "${BUILD_FLAGS[@]}" -t seri-backend:latest ./backend
fi

if [[ "$BUILD_FRONTEND" -eq 1 ]]; then
  log "4b/6 Building seri-frontend (linux/amd64)"
  # EMPTY on purpose. frontend/src/lib/api.ts falls back to "" which means "call the same
  # origin the page came from", so the browser hits http://<server>/api/... through Caddy.
  # Passing it explicitly here rather than relying on the compose file, because the compose
  # file that runs on the server (docker-compose.deploy.yml) is not in this repo.
  docker build "${BUILD_FLAGS[@]}" \
    --build-arg NEXT_PUBLIC_BACKEND_URL= \
    -t seri-frontend:latest ./frontend
fi

# ------------------------------------------------------- 5. prove no env file leaked
# This is the single most important check in the script. frontend/.env.local on this
# laptop reads NEXT_PUBLIC_BACKEND_URL=http://127.0.0.1:8001. Baked into the bundle, every
# browser on the SDC network would call its own localhost and the app would be completely
# dead -- while presenting as a CORS or network error, which sends you looking in the
# wrong place. .dockerignore already excludes .env* from the build context, but that
# protection is SILENT when it fails: a typo there, or a stray frontend/.env.production,
# still produces a perfectly clean build. So verify the artifact, not the intention.
log "5/6  Checking the built images for a leaked backend URL"
check_image() {
  local img="$1"
  local bad
  # Everything under /app is scanned except package.json, which legitimately carries a
  # local URL in its `types:gen` script and never executes in the container -- it is only
  # present because Next.js copies it into the standalone output. Excluding it by name
  # rather than narrowing to .next/ keeps the net over node_modules, public/ and server.js.
  #
  # MSYS_NO_PATHCONV inline: the /app paths below are inside the container, and Git Bash
  # would otherwise be free to rewrite them into C:\app.
  bad="$(MSYS_NO_PATHCONV=1 docker run --rm --entrypoint sh "$img" -c '
      grep -rlE "127\.0\.0\.1:8001|localhost:8001" /app 2>/dev/null \
        | grep -v "^/app/package\.json$" | head -5
      find /app -maxdepth 3 -name ".env*" 2>/dev/null | head -5
    ' || true)"
  if [[ -n "$bad" ]]; then
    echo "       offending files:"
    printf '%s\n' "$bad" | sed 's/^/         /'
    # Show the actual lines too -- a bare filename is not enough to tell a real bake from
    # an inert reference, which is exactly the call you have to make in a hurry here.
    MSYS_NO_PATHCONV=1 docker run --rm --entrypoint sh "$img" -c \
      'grep -rnE "127\.0\.0\.1:8001|localhost:8001" /app 2>/dev/null \
         | grep -v "^/app/package\.json:" | head -5' 2>/dev/null | cut -c1-160 | sed 's/^/         /' || true
    die "${img} contains a hardcoded local backend URL or an .env file — NOT shipping.
       Check frontend/.dockerignore still lists .env and .env.* , and that the build
       was passed --build-arg NEXT_PUBLIC_BACKEND_URL= (empty)."
  fi
  echo "     ${img}: clean (no baked 127.0.0.1:8001 or localhost:8001, no .env*)"
}
if [[ "$BUILD_BACKEND"  -eq 1 ]]; then check_image seri-backend:latest;  fi
if [[ "$BUILD_FRONTEND" -eq 1 ]]; then check_image seri-frontend:latest; fi

# ---------------------------------------------------------------- 6. transfer
log "6/6  Transferring to ${SERVER}"
ssh -o BatchMode=yes "$SERVER" "mkdir -p ~/${STAGING} && rm -f ~/${STAGING}/*.tar.gz"

save_image() {
  local img="$1" name="$2"
  echo "     saving ${img} ..."
  docker save "$img" | gzip -1 > "${OUT}/${name}.tar.gz"
  echo "     ${name}.tar.gz  $(du -h "${OUT}/${name}.tar.gz" | cut -f1)"
}
if [[ "$BUILD_BACKEND"  -eq 1 ]]; then save_image seri-backend:latest  seri-backend;  fi
if [[ "$BUILD_FRONTEND" -eq 1 ]]; then save_image seri-frontend:latest seri-frontend; fi

# deploy.sh travels with the payload and is run from the staging directory, not from the
# working tree. Two reasons: the version that runs always matches the images it is loading,
# and it solves the bootstrap -- on the very first offline deploy the copy checked out on
# the server predates --offline and would reject the flag. The git merge inside deploy.sh
# then brings the same file into the working tree for next time.
# Strip CR rather than plain cp: .gitattributes pins *.sh to LF, but that only helps on a
# checkout that honours it. If this working copy ever ends up CRLF, bash on the server dies
# with $'\r': command not found — an error that points nowhere near the cause.
tr -d '\r' < deploy.sh > "${OUT}/deploy.sh"

scp -o BatchMode=yes -q "${OUT}"/* "${SERVER}:~/${STAGING}/"
ssh -o BatchMode=yes "$SERVER" "ls -lh ~/${STAGING}/ | tail -n +2 | sed 's/^/     /'"

if [[ "$DO_DEPLOY" -eq 0 ]]; then
  log "Staged. To deploy:"
  echo "     ssh ${SERVER} 'cd ${APP_DIR} && bash ~/${STAGING}/deploy.sh --offline --yes'"
  echo "     or re-run:  ./ship.sh --deploy"
  exit 0
fi

log "Deploying (deploy.sh --offline --yes)"
ssh -o BatchMode=yes "$SERVER" "cd ${APP_DIR} && bash ~/${STAGING}/deploy.sh --offline --yes"
