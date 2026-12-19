#!/usr/bin/env bash
# Run ONCE on a fresh Oracle Cloud Ubuntu server, as the normal user (ubuntu), not root:
#     bash deploy/oracle/setup.sh
# It installs Docker, opens web ports 80 and 443 in the server's own firewall, and adds swap on small servers.
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as the normal user (ubuntu), not as root." >&2
  exit 1
fi

echo "== 1/3 Docker"
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL https://get.docker.com | sudo sh        # Docker's own install script
fi
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"

echo "== 2/3 Server firewall: allow web ports 80 and 443"
# Oracle's Ubuntu image ends its INPUT rules with a REJECT, so new ACCEPT rules must go in front of it.
# (The Oracle console "Security List" is a second, separate firewall: see DEPLOY_ORACLE.md.)
for port in 80 443; do
  if ! sudo iptables -C INPUT -p tcp --dport "$port" -m state --state NEW -j ACCEPT 2>/dev/null; then
    pos="$(sudo iptables -L INPUT --line-numbers -n | awk '/REJECT/ {print $1; exit}' || true)"
    if [ -n "${pos:-}" ]; then
      sudo iptables -I INPUT "$pos" -p tcp --dport "$port" -m state --state NEW -j ACCEPT
    else
      sudo iptables -A INPUT -p tcp --dport "$port" -m state --state NEW -j ACCEPT
    fi
  fi
done
if command -v netfilter-persistent >/dev/null 2>&1; then
  sudo netfilter-persistent save
else
  echo "NOTE: rules would be lost at reboot. Fix:  sudo apt-get install -y iptables-persistent   then run this script again."
fi

echo "== 3/3 Swap (small servers run out of memory while building)"
mem_mb="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)"
if [ "$mem_mb" -lt 3000 ] && [ "$(swapon --show --noheadings | wc -l)" -eq 0 ]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  echo "Added 2 GB swap."
else
  echo "Swap not needed (memory ${mem_mb} MB, swap already present or plenty of memory)."
fi

echo
echo "Done. Next: log out and log in again (so the docker group applies), then:"
echo "  cd ~/hr-connect/deploy/oracle && cp .env.example .env && nano .env && docker compose up -d --build"
