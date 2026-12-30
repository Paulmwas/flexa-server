#!/usr/bin/env bash
# Render build (same pattern as JaliMind). Free plan has no pre-deploy step, so migrations run here.
set -o errexit

pip install -r requirements.txt
python manage.py migrate --noinput
