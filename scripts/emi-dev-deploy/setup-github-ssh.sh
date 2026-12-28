#!/usr/bin/env bash
# Run as emi-ai-dev. Creates a repo-scoped deploy key and switches origin to SSH.
set -euo pipefail
KEY=~/.ssh/emi_ai_deploy
mkdir -p ~/.ssh && chmod 700 ~/.ssh
[[ -f $KEY ]] || ssh-keygen -t ed25519 -N '' -C "emi-ai-dev deploy key" -f "$KEY"
ssh-keyscan -p 443 -t ed25519 ssh.github.com >> ~/.ssh/known_hosts 2>/dev/null
grep -q 'Host github-emi' ~/.ssh/config 2>/dev/null || cat >> ~/.ssh/config <<C
Host github-emi
  HostName ssh.github.com
  Port 443
  User git
  IdentityFile $KEY
  IdentitiesOnly yes
C
chmod 600 ~/.ssh/config
git -C /root/open-webui-enterprise remote set-url origin git@github-emi:SY3D-A3/emi-ai-open-webui.git
echo; echo "Add this PUBLIC key at GitHub > repo > Settings > Deploy keys (tick 'Allow write access'):"; echo
cat "$KEY.pub"
echo; echo "Then test:  ssh -T git@github-emi   and   git push origin emi-ai-branding"
