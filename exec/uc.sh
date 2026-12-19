#!/bin/sh
# Container entrypoint, healthcheck, CLI wrapper, and catalog/schema setup
# for Unity Catalog OSS. Mounted read-only at /exec/uc.sh by compose.yaml.
set -eu

UC_BIN=/home/unitycatalog/bin/uc
TOKEN_FILE=/unitycatalog/etc/conf/token.txt

uc() { "$UC_BIN" --auth_token "$(cat "$TOKEN_FILE")" "$@"; }

cmd="${1:-}"; shift || true
case "$cmd" in
  start)
    # Restrict new files on first boot. The mask does not change existing files.
    umask 077
    # The UC_HOME mount hides the bundled logging configs. Preserve local edits on restart.
    cp -n /home/unitycatalog/etc/conf/*.log4j2.properties /unitycatalog/etc/conf/
    exec /home/unitycatalog/bin/start-uc-server ;;
  health)
    test -s "$TOKEN_FILE"
    # Expect 401 on the anonymous request. A 200 would mean the catalogs
    # endpoint answered without requiring the token.
    wget -S --spider http://127.0.0.1:8080/api/2.1/unity-catalog/catalogs 2>&1 | grep -Eq 'HTTP/1\.[01] 401' ;;
  cli) uc "$@" ;;
  setup)
    # Check existence first so reruns stay idempotent while genuine create errors still fail `task uc:up`.
    uc catalog get --name "$1" >/dev/null 2>&1 || uc catalog create --name "$1"
    uc schema get --full_name "$1.$2" >/dev/null 2>&1 || uc schema create --catalog "$1" --name "$2" ;;
  *) echo "usage: $0 {start|health|cli [args...]|setup <catalog> <schema>}" >&2; exit 2 ;;
esac
