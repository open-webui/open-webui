set -eu
PARTIAL="$ROOT/partial/$STEM"
mkdir -p "$PARTIAL" "$MODELS"
echo $$ > "$ROOT/pull.pid"

DONE=0
for FILE in $FILES; do
  OUT="$PARTIAL/$(basename "$FILE")"
  if [ ! -f "$OUT" ]; then
    curl -fLsS -C - "https://huggingface.co/$REPO/resolve/main/$FILE" -o "$OUT.part" &
    CURL=$!
    echo "$$ $CURL" > "$ROOT/pull.pid"
    while kill -0 "$CURL" 2>/dev/null; do
      echo "OPEN_WEBUI:progress:$((DONE + $(wc -c < "$OUT.part" 2>/dev/null || echo 0)))"
      sleep 1
    done
    wait "$CURL" || { echo "OPEN_WEBUI:error:Downloading $FILE failed."; exit 2; }
    mv "$OUT.part" "$OUT"
  fi
  DONE=$((DONE + $(wc -c < "$OUT")))
  echo "OPEN_WEBUI:progress:$DONE"
done

if [ "$SINGLE" = 1 ]; then
  mv "$PARTIAL"/* "$MODELS/"
  rmdir "$PARTIAL"
else
  rm -rf "$MODELS/$STEM"
  mv "$PARTIAL" "$MODELS/$STEM"
fi
rm -f "$ROOT/pull.pid"
curl -s -o /dev/null "http://127.0.0.1:$PORT/models?reload=1" || true
echo "OPEN_WEBUI:done"
