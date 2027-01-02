echo "os=$(uname -s)"
echo "arch=$(uname -m)"
if command -v nvidia-smi >/dev/null 2>&1; then
  echo "gpu=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n 1)"
  echo "cuda=$(nvidia-smi 2>/dev/null | sed -n 's/.*CUDA \(UMD \)\{0,1\}Version: *\([0-9.]*\).*/\2/p' | head -n 1)"
fi
if [ -d /opt/rocm ] || command -v rocminfo >/dev/null 2>&1; then echo "rocm=1"; fi
if command -v vulkaninfo >/dev/null 2>&1 && vulkaninfo --summary >/dev/null 2>&1; then echo "vulkan=1"; fi
for tool in curl tar zstd; do
  if command -v "$tool" >/dev/null 2>&1; then echo "$tool=1"; fi
done
taken=" "
for file in "${RUNTIMES:-${OPEN_WEBUI_MACHINES_DIR:-$HOME/.open-webui}}"/*/port; do
  if [ -f "$file" ]; then taken="$taken$(cat "$file") "; fi
done
port=49152
while case "$taken" in *" $port "*) true ;; *) curl -s -o /dev/null -m 2 "http://127.0.0.1:$port/"; [ $? -ne 7 ] ;; esac; do
  port=$((port+1))
done
echo "port=$port"
