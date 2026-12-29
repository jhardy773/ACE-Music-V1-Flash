#!/usr/bin/env bash
# One-command Apple Silicon Mac launcher for ACE Music V1 Flash (Producer Fork).
# First run: installs missing Rust/uv, builds release binary, prepares MLX env,
# downloads models from official Hugging Face, and launches Producer Mode Web UI.
# Subsequent runs: instant offline startup straight into http://127.0.0.1:23765.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MARKER_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/acemusic"
MARKER_FILE="$MARKER_DIR/.mac_quickstart_ready"

PORT="23765"
DO_UPDATE=0
DO_REBUILD=0
DO_SETUP=0
OPEN_BROWSER=1
SKIP_WARMUP=1
EXTRA_SERVE_ARGS=()

usage() {
  cat <<'EOF'
Usage: ./mac_quickstart.sh [OPTIONS]

Options:
  --fast-start    Skip the throwaway startup warmup song (default; Ready in ~8s)
  --full-warmup   Run the full upstream startup warmup song before Ready
  --setup         Re-run `acemusic setup` and `acemusic download --source huggingface`
  --update        Pull latest producer/main commits and rebuild the release binary
  --rebuild       Rebuild target/release/acemusic from source
  --port <PORT>   Port for the local Web UI / API (default: 23765)
  --allow-online  Start the server with online cloud providers enabled (offline by default)
  --no-open       Do not automatically open the browser when ready
  -h, --help      Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --fast-start) SKIP_WARMUP=1; shift ;;
    --full-warmup) SKIP_WARMUP=0; shift ;;
    --setup) DO_SETUP=1; shift ;;
    --update) DO_UPDATE=1; DO_REBUILD=1; shift ;;
    --rebuild) DO_REBUILD=1; shift ;;
    --port)
      if [[ $# -lt 2 ]]; then
        echo "Error: --port requires a value" >&2
        exit 2
      fi
      PORT="$2"; shift 2 ;;
    --allow-online) EXTRA_SERVE_ARGS+=("--allow-online"); shift ;;
    --no-open) OPEN_BROWSER=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

cd "$REPO_DIR"

# Ensure common user tool paths are active
[[ -f "$HOME/.cargo/env" ]] && source "$HOME/.cargo/env"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "[warn] This quickstart is tuned for Apple Silicon macOS (detected $(uname -s)/$(uname -m)). Continuing anyway..."
fi

if [[ "$DO_UPDATE" -eq 1 ]]; then
  echo "==> Updating producer/main..."
  git fetch origin producer/main
  git checkout producer/main
  git pull --ff-only origin producer/main
fi

# 1. Ensure Rust / Cargo
if ! command -v cargo >/dev/null 2>&1; then
  echo "==> Installing Rust toolchain (rustup)..."
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
  # shellcheck disable=SC1091
  source "$HOME/.cargo/env"
fi

# 2. Ensure uv
if ! command -v uv >/dev/null 2>&1; then
  echo "==> Installing uv..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

# 3. Build native Rust CLI + web daemon (first run or --rebuild/--update)
BIN="$REPO_DIR/target/release/acemusic"
if [[ ! -x "$BIN" || "$DO_REBUILD" -eq 1 ]]; then
  echo "==> Building release binary (cargo build --release --locked)..."
  cargo build --release --locked
fi

mkdir -p "$HOME/.local/bin"
ln -sf "$BIN" "$HOME/.local/bin/acemusic"

# 4. First-time MLX setup & official Hugging Face model download
if [[ ! -f "$MARKER_FILE" || "$DO_SETUP" -eq 1 ]]; then
  echo "==> Preparing Apple Silicon MLX Python environment..."
  "$BIN" setup
  echo "==> Downloading ACE Music V1 Flash weights (official Hugging Face)..."
  "$BIN" download --source huggingface
  mkdir -p "$MARKER_DIR"
  date -u +"%Y-%m-%dT%H:%M:%SZ" > "$MARKER_FILE"
  echo "==> First-time setup complete. Future launches stay 100% offline."
fi

URL="http://127.0.0.1:${PORT}"

# 5. Open browser automatically once the local server starts listening
if [[ "$OPEN_BROWSER" -eq 1 ]] && command -v open >/dev/null 2>&1; then
  (
    for _ in $(seq 1 120); do
      if curl -fsS "${URL}/api/info" >/dev/null 2>&1; then
        open "$URL"
        exit 0
      fi
      sleep 1
    done
  ) &
  OPENER_PID=$!
  trap 'kill "$OPENER_PID" 2>/dev/null || true' EXIT
fi

if [[ "$SKIP_WARMUP" -eq 1 ]]; then
  export ACEMUSIC_SKIP_WARMUP=1
  echo "==> Starting ACE Music V1 Flash (Producer Fork · fast-start) at ${URL}"
else
  unset ACEMUSIC_SKIP_WARMUP
  echo "==> Starting ACE Music V1 Flash (Producer Fork · full warmup) at ${URL}"
fi
echo "    Press Ctrl+C to stop and free unified memory."
if [[ "${#EXTRA_SERVE_ARGS[@]}" -gt 0 ]]; then
  "$BIN" serve --port "$PORT" "${EXTRA_SERVE_ARGS[@]}"
else
  "$BIN" serve --port "$PORT"
fi
