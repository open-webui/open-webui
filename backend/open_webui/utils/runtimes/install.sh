set -eu
ROOT="${RUNTIMES:-${OPEN_WEBUI_MACHINES_DIR:-$HOME/.open-webui}}/$ID"
MODELS="${MODELS:-${OPEN_WEBUI_MACHINES_DIR:-$HOME/.open-webui}/models}"
mkdir -p "$ROOT"
chmod 700 "$ROOT"
echo "OPEN_WEBUI:root:$ROOT"
if [ -x "$ROOT/stop.sh" ]; then "$ROOT/stop.sh"; fi

q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

echo "OPEN_WEBUI:step:install"
rm -rf "$ROOT/dist"
mkdir -p "$ROOT/dist"
set -- $FILES
while [ $# -gt 0 ]; do
  URL="$1"; SUM="$2"; shift 2
  curl -fLsS "$URL" -o "$ROOT/download"
  if command -v sha256sum >/dev/null 2>&1; then GOT="$(sha256sum "$ROOT/download")"; else GOT="$(shasum -a 256 "$ROOT/download")"; fi
  if [ "${GOT%% *}" != "$SUM" ]; then
    rm -f "$ROOT/download"
    echo "OPEN_WEBUI:error:$(basename "$URL") does not match its checksum."
    exit 2
  fi
  case "$URL" in
    *.tar.zst) zstd -dcq "$ROOT/download" | tar -xf - -C "$ROOT/dist" ;;
    *) tar -xzf "$ROOT/download" -C "$ROOT/dist" ;;
  esac
  rm -f "$ROOT/download"
done
NAME=llama-server
if [ "$TYPE" = ollama ]; then NAME=ollama; fi
BIN="$(find "$ROOT/dist" -type f -name "$NAME" | head -n 1)"
[ -n "$BIN" ] || { echo "OPEN_WEBUI:error:$NAME was not in the download."; exit 2; }
chmod 755 "$BIN"
MATCH="$BIN"
if [ "$TYPE" = ollama ]; then
  set -- "$BIN" serve
else
  mkdir -p "$MODELS"
  set -- "$BIN" --host 127.0.0.1 --port "$PORT" --models-dir "$MODELS"
fi

echo "OPEN_WEBUI:step:configure"
{
  echo '#!/bin/sh'
  if [ "$TYPE" = ollama ]; then echo "export OLLAMA_HOST=$(q "127.0.0.1:$PORT")"; fi
  if [ "$TYPE" = llama.cpp ]; then
    LIBS="$(find "$ROOT/dist" -type f \( -name '*.so*' -o -name '*.dylib' \) -exec dirname {} \; | sort -u | tr '\n' ':')"
    echo "export LD_LIBRARY_PATH=$(q "$LIBS")\"\${LD_LIBRARY_PATH:-}\""
  fi
  printf 'exec'
  for ARG in "$@"; do printf ' %s' "$(q "$ARG")"; done
  echo
} > "$ROOT/run.sh"
printf '%s' "$MATCH" > "$ROOT/match"
printf '%s' "$PORT" > "$ROOT/port"

cat > "$ROOT/start.sh" <<'EOF'
#!/bin/sh
ROOT="$(cd "$(dirname "$0")" && pwd)"
MATCH="$(cat "$ROOT/match")"
PORT="$(cat "$ROOT/port")"
ours() { { ps -ww -eo pid=,args= || for dir in /proc/[0-9]*; do printf '%s %s\n' "${dir#/proc/}" "$(tr '\0\n' '  ' <"$dir/cmdline")"; done; } 2>/dev/null | awk -v m="$MATCH" 'index($0, m) && $2 !~ /(^|\/)awk$/ {print $1}'; }
ready() { [ -n "$(ours)" ] && curl -s -o /dev/null "http://127.0.0.1:$PORT/"; }
PID=""
wait_ready() { i=0; while [ $i -lt 300 ]; do ready && return 0; [ -z "$PID" ] || kill -0 "$PID" 2>/dev/null || return 1; sleep 0.1; i=$((i+1)); done; [ -n "$(ours)" ]; }

ready && exit 0
i=0
until mkdir "$ROOT/start.lock" 2>/dev/null; do
  holder="$(cat "$ROOT/start.lock/pid" 2>/dev/null || true)"
  if [ -n "$holder" ] && ! kill -0 "$holder" 2>/dev/null; then rm -rf "$ROOT/start.lock"; continue; fi
  ready && exit 0
  i=$((i+1)); [ $i -lt 600 ] || { echo "start.sh: timed out waiting for lock" >&2; exit 1; }
  sleep 0.1
done
echo $$ > "$ROOT/start.lock/pid"
trap 'rm -rf "$ROOT/start.lock"' EXIT
if [ -z "$(ours)" ]; then
  cd "$ROOT"
  nohup sh "$ROOT/run.sh" >>"$ROOT/server.log" 2>&1 </dev/null &
  PID=$!
fi
wait_ready || { echo "start.sh: the runtime did not come up, see $ROOT/server.log" >&2; tail -20 "$ROOT/server.log" >&2; exit 1; }
EOF

cat > "$ROOT/stop.sh" <<'EOF'
#!/bin/sh
ROOT="$(cd "$(dirname "$0")" && pwd)"
MATCH="$(cat "$ROOT/match")"
ours() { { ps -ww -eo pid=,args= || for dir in /proc/[0-9]*; do printf '%s %s\n' "${dir#/proc/}" "$(tr '\0\n' '  ' <"$dir/cmdline")"; done; } 2>/dev/null | awk -v m="$MATCH" 'index($0, m) && $2 !~ /(^|\/)awk$/ {print $1}'; }
pids="$(ours)"
[ -n "$pids" ] && kill $pids 2>/dev/null
i=0; while [ -n "$(ours)" ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i+1)); done
pids="$(ours)"; [ -n "$pids" ] && kill -9 $pids 2>/dev/null
exit 0
EOF
chmod 700 "$ROOT/run.sh" "$ROOT/start.sh" "$ROOT/stop.sh"

echo "OPEN_WEBUI:step:start"
ours() { { ps -ww -eo pid=,args= || for dir in /proc/[0-9]*; do printf '%s %s\n' "${dir#/proc/}" "$(tr '\0\n' '  ' <"$dir/cmdline")"; done; } 2>/dev/null | awk -v m="$MATCH" 'index($0, m) && $2 !~ /(^|\/)awk$/ {print $1}'; }
if [ -z "$(ours)" ]; then
  code=0; curl -s -o /dev/null -m 2 "http://127.0.0.1:$PORT/" || code=$?
  [ $code -eq 7 ] || { echo "OPEN_WEBUI:error:Port $PORT is already in use on this computer. Choose another port."; exit 2; }
fi
"$ROOT/start.sh"

echo "OPEN_WEBUI:step:model"
until curl -fs -o /dev/null "http://127.0.0.1:$PORT$READY"; do
  if [ -z "$(ours)" ]; then
    tail -n 20 "$ROOT/server.log"
    echo "OPEN_WEBUI:error:$(tail -n 1 "$ROOT/server.log")"
    exit 2
  fi
  sleep 2
done
echo "OPEN_WEBUI:step:ready"
