#!/usr/bin/env bash
# Usage: ./push_to_github.sh https://github.com/<you>/<repository>.git
# Pushes this folder to an EMPTY GitHub repository as branch "main".
set -euo pipefail
cd "$(dirname "$0")"
URL="${1:-}"
if [ -z "$URL" ]; then echo "Usage: ./push_to_github.sh https://github.com/<you>/<repository>.git"; exit 1; fi
command -v git >/dev/null || { echo "git is not installed. Install it from https://git-scm.com and run this again."; exit 1; }
if [ -f .env ]; then echo "Note: .env is listed in .gitignore and will not be uploaded."; fi
[ -d .git ] || git init -q
git symbolic-ref HEAD refs/heads/main 2>/dev/null || git checkout -q -B main
git config user.name  >/dev/null 2>&1 || git config user.name  "${GIT_AUTHOR_NAME:-SKYWARD owner}"
git config user.email >/dev/null 2>&1 || git config user.email "${GIT_AUTHOR_EMAIL:-owner@users.noreply.github.com}"
git add -A
if git diff --cached --quiet; then echo "Nothing new to commit."; else git commit -q -m "SKYWARD: reliability budget simulator"; fi
if git remote get-url origin >/dev/null 2>&1; then git remote set-url origin "$URL"; else git remote add origin "$URL"; fi
echo "Pushing to $URL"
echo "When asked for a password, paste a personal access token (not your account password)."
git push -u origin main
echo "Done. Repository: ${URL%.git}"
