#!/usr/bin/env bash
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_DIR="${1:-}"
VERSION="$(tr -d '[:space:]' < "$SOURCE_DIR/VERSION")"
REPO_URL="https://github.com/kinseal/KingSeal-BTC-PaperLab.git"

if [ -z "$TARGET_DIR" ]; then
  echo "Usage: $0 /path/to/your/existing/KingSeal-BTC-PaperLab-git-folder" >&2
  exit 2
fi
TARGET_DIR="$(realpath "$TARGET_DIR")"
if [ ! -d "$TARGET_DIR/.git" ]; then
  echo "Target folder is not an existing Git repository: $TARGET_DIR" >&2
  exit 1
fi
REMOTE="$(git -C "$TARGET_DIR" remote get-url origin 2>/dev/null || true)"
if [ "$REMOTE" != "$REPO_URL" ] && [ "$REMOTE" != "git@github.com:kinseal/KingSeal-BTC-PaperLab.git" ]; then
  echo "Unexpected origin remote: $REMOTE" >&2
  echo "Expected: $REPO_URL" >&2
  exit 1
fi
BRANCH="$(git -C "$TARGET_DIR" branch --show-current)"
if [ "$BRANCH" != "main" ]; then
  echo "Switch the existing project to branch 'main' first (current: $BRANCH)." >&2
  exit 1
fi
if [ -n "$(git -C "$TARGET_DIR" status --porcelain)" ]; then
  echo "Target repository has uncommitted changes. Commit or stash them first; nothing was copied." >&2
  exit 1
fi
if git -C "$TARGET_DIR" rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null; then
  echo "Tag v$VERSION already exists locally. Refusing to overwrite it." >&2
  exit 1
fi

# Copy only project source, tests and the release workflow; preserve target .git history.
for item in main.py updater.py run.sh install_desktop.sh release.sh README.md VERSION \
            .gitignore .github tests sync_github.sh kingseal-btc-paperlab.png; do
  if [ -e "$SOURCE_DIR/$item" ]; then
    rm -rf "$TARGET_DIR/$item"
    cp -a "$SOURCE_DIR/$item" "$TARGET_DIR/$item"
  fi
done
chmod +x "$TARGET_DIR/run.sh" "$TARGET_DIR/install_desktop.sh" "$TARGET_DIR/release.sh" "$TARGET_DIR/sync_github.sh"

git -C "$TARGET_DIR" add -A
if git -C "$TARGET_DIR" diff --cached --quiet; then
  echo "No source changes to publish." >&2
  exit 1
fi
git -C "$TARGET_DIR" commit -m "Release v$VERSION: scrollable glass UI and strategy filters"
git -C "$TARGET_DIR" tag -a "v$VERSION" -m "KingSeal BTC PaperLab v$VERSION"
git -C "$TARGET_DIR" push origin main
git -C "$TARGET_DIR" push origin "v$VERSION"

echo
echo "Published source commit and tag v$VERSION. GitHub Actions should now validate and publish the release asset."
echo "Monitor: https://github.com/kinseal/KingSeal-BTC-PaperLab/actions"
