#!/usr/bin/env bash
# Fails if any video/audio/image file is tracked in git (only the brand logo is allowed).
set -euo pipefail
bad=$(git ls-files | grep -Ei '\.(mp4|mov|webm|mkv|wav|mp3|m4a|aac|flac|ogg|png|jpe?g|gif|webp|bmp|tiff?)$' \
      | grep -v '^assets/brand/logo\.png$' || true)
if [ -n "$bad" ]; then
  echo "Media files must not be committed:"; echo "$bad"; exit 1
fi
echo "no media in git ✅"
