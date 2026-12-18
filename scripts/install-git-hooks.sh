#!/bin/sh
# Points this repository's hooks at scripts/git-hooks (guardrails.md, "Git hooks"). Run once: sh scripts/install-git-hooks.sh
set -e
root=$(git rev-parse --show-toplevel)
chmod +x "$root/scripts/git-hooks/pre-commit" "$root/scripts/git-hooks/commit-msg"
git -C "$root" config core.hooksPath scripts/git-hooks
echo "core.hooksPath set to scripts/git-hooks: pre-commit and commit-msg are active (git commit --no-verify skips them)."
