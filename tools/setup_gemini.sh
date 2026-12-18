#!/usr/bin/env bash
# Creates a free Gemini API key and stores it as the GEMINI_API_KEY Actions secret.
# Run in Google Cloud Shell (gcloud + gh already signed in). The key is never printed.
set -euo pipefail
REPO=karoonaiagent3-ux/soi-squad-comedy
PROJECT=$(gcloud config get-value project 2>/dev/null || true)
if [ -z "$PROJECT" ] || [ "$PROJECT" = "(unset)" ]; then
  PROJECT="soi-squad-gemini-$RANDOM"
  echo "Creating Google Cloud project $PROJECT ..."
  gcloud projects create "$PROJECT" --name="Soi Squad Gemini" --quiet
  gcloud config set project "$PROJECT" --quiet
fi
echo "Using project: $PROJECT"
gcloud services enable generativelanguage.googleapis.com apikeys.googleapis.com --quiet
KEY=$(gcloud services api-keys create --display-name="soi-squad-gemini" \
      --api-target=service=generativelanguage.googleapis.com \
      --format="value(response.keyString)" --quiet 2>/dev/null)
[ -n "$KEY" ] || { echo "Key creation failed"; exit 1; }
printf '%s' "$KEY" | gh secret set GEMINI_API_KEY -R "$REPO"
unset KEY
echo "Done: GEMINI_API_KEY saved (not shown). Free tier, no billing needed."
