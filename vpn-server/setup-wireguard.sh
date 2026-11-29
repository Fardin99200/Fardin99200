#!/usr/bin/env bash
# Rare Cash: apna khud ka WireGuard VPN server (Ubuntu 20.04 / 22.04 / 24.04).
# Oracle Cloud Free Tier, Vultr, DigitalOcean, Hetzner, AWS... kisi bhi Ubuntu server pe chalta hai.
#
#   curl -fsSL https://raw.githubusercontent.com/Fardin99200/Fardin99200/claude/happy-goodall-bnoyd8/vpn-server/setup-wireguard.sh | sudo bash
#
# Dobara chalane pe ek aur device ki config banti hai:   sudo bash setup-wireguard.sh laptop
set -euo pipefail

PORT="${PORT:-51820}"
CLIENT="${1:-rarecash-us}"
NET="10.66.66"

if [ "$(id -u)" -ne 0 ]; then echo "sudo ke saath chalao: sudo bash $0"; exit 1; fi
case "$CLIENT" in *[!A-Za-z0-9_-]*) echo "Naam mein sirf letters, numbers, - aur _ chalenge"; exit 1;; esac

echo "==> WireGuard install ho raha hai..."
export DEBIAN_FRONTEND=noninteractive
echo iptables-persistent iptables-persistent/autosave_v4 boolean true | debconf-set-selections
echo iptables-persistent iptables-persistent/autosave_v6 boolean true | debconf-set-selections
apt-get update -y -qq
apt-get install -y -qq wireguard iptables iptables-persistent curl >/dev/null

NIC="$(ip -4 route show default | awk '{print $5; exit}')"
PUBIP="$(curl -4 -fsS --max-time 10 https://api.ipify.org || curl -4 -fsS --max-time 10 https://ifconfig.me)"
[ -n "$NIC" ] && [ -n "$PUBIP" ] || { echo "Network interface ya public IP nahi mila"; exit 1; }

mkdir -p /etc/wireguard && chmod 700 /etc/wireguard
cd /etc/wireguard
umask 077
[ -f server.key ] || { wg genkey > server.key; wg pubkey < server.key > server.pub; }
SERVER_PUB="$(cat server.pub)"

if [ ! -f wg0.conf ]; then
  cat > wg0.conf <<CONF
[Interface]
Address = ${NET}.1/24
ListenPort = ${PORT}
PrivateKey = $(cat server.key)
PostUp = iptables -t nat -A POSTROUTING -s ${NET}.0/24 -o ${NIC} -j MASQUERADE; iptables -I FORWARD 1 -i wg0 -j ACCEPT; iptables -I FORWARD 1 -o wg0 -m state --state RELATED,ESTABLISHED -j ACCEPT
PostDown = iptables -t nat -D POSTROUTING -s ${NET}.0/24 -o ${NIC} -j MASQUERADE; iptables -D FORWARD -i wg0 -j ACCEPT; iptables -D FORWARD -o wg0 -m state --state RELATED,ESTABLISHED -j ACCEPT
CONF
fi

if grep -q "^# client: ${CLIENT}$" wg0.conf; then
  echo "'${CLIENT}' naam ki config pehle se hai: /root/${CLIENT}.conf  (naya device ho to doosra naam do)"
  cat "/root/${CLIENT}.conf"
  exit 0
fi

N="$(grep -c '^\[Peer\]' wg0.conf || true)"
IP="${NET}.$((N + 2))"
CPRIV="$(wg genkey)"
CPUB="$(echo "$CPRIV" | wg pubkey)"
PSK="$(wg genpsk)"
cat >> wg0.conf <<CONF

[Peer]
# client: ${CLIENT}
PublicKey = ${CPUB}
PresharedKey = ${PSK}
AllowedIPs = ${IP}/32
CONF

echo "==> Internet forwarding aur firewall..."
echo "net.ipv4.ip_forward=1" > /etc/sysctl.d/99-rarecash-wireguard.conf
sysctl -q -p /etc/sysctl.d/99-rarecash-wireguard.conf
systemctl stop wg-quick@wg0 2>/dev/null || true
# Oracle ke Ubuntu images mein firewall sab block karta hai: WireGuard ka port kholo (aur save karo)
iptables -C INPUT -p udp --dport "${PORT}" -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p udp --dport "${PORT}" -j ACCEPT
netfilter-persistent save >/dev/null 2>&1 || true
systemctl enable -q wg-quick@wg0
systemctl start wg-quick@wg0

cat > "/root/${CLIENT}.conf" <<CONF
[Interface]
PrivateKey = ${CPRIV}
Address = ${IP}/32
DNS = 1.1.1.1

[Peer]
PublicKey = ${SERVER_PUB}
PresharedKey = ${PSK}
Endpoint = ${PUBIP}:${PORT}
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25
CONF
chmod 600 "/root/${CLIENT}.conf"

echo
echo "✅ VPN server ready!  (server IP: ${PUBIP}, port UDP ${PORT})"
echo "Neeche ki POORI config copy karo (dono lines ke beech ka sab), aur Rare Cash → Settings → VPN →"
echo "'…ya config yahan paste karo' mein paste karke Save → Connect dabao."
echo "Ye config kisi ko mat dena: isse koi bhi tumhara VPN use kar sakta hai."
echo "------------------------------------------------------------------"
cat "/root/${CLIENT}.conf"
echo "------------------------------------------------------------------"
echo "Yaad rakho: cloud ke firewall (Oracle: Security List) mein UDP ${PORT} khula hona chahiye."
