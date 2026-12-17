#!/usr/bin/env bash
# Download the kokoro-onnx model files from the official GitHub release (cached in Actions, never committed).
set -euo pipefail
mkdir -p models
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1
for f in kokoro-v1.0.onnx voices-v1.0.bin; do
  [ -s "models/$f" ] || curl -fsSL --retry 3 -o "models/$f" "$base/$f"
done
ls -la models
