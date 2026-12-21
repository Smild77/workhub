#!/usr/bin/env bash
# Make the HTTPS certificates for the internal network. No questions asked.
#
#   ./scripts/make-certs.sh                  localhost + 127.0.0.1 only
#   ./scripts/make-certs.sh 10.0.5.20 workhub.local   also these hosts / IPs
#
# Creates in deploy/certs/ :
#   ca.crt / ca.key        our own "company CA" (10 years). Made ONCE. Install ca.crt
#                          on phones/PCs so browsers trust the site (see README there).
#   server.crt / server.key  the site certificate (~2 years), signed by the CA.
# Run again to renew server.crt or add a new IP: the CA is kept, so devices that
# already trust ca.crt don't need anything. Only needs openssl.
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

dir=deploy/certs
mkdir -p "$dir"

# Build the subjectAltName list: localhost, 127.0.0.1 and every argument.
# Arguments may also be comma-separated (DJANGO_ALLOWED_HOSTS style).
san="DNS:localhost,IP:127.0.0.1"
seen=" localhost 127.0.0.1 "
for arg in "$@"; do
  IFS=',' read -r -a parts <<< "$arg"
  for h in "${parts[@]}"; do
    h="$(echo "$h" | tr -d ' \r')"
    [ -z "$h" ] && continue
    case "$seen" in *" $h "*) continue ;; esac
    seen="$seen$h "
    if [[ "$h" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || [[ "$h" == *:* ]]; then
      san="$san,IP:$h"
    else
      san="$san,DNS:$h"
    fi
  done
done

if [ ! -f "$dir/ca.crt" ] || [ ! -f "$dir/ca.key" ]; then
  openssl req -x509 -newkey rsa:4096 -nodes -sha256 -days 3650 \
    -keyout "$dir/ca.key" -out "$dir/ca.crt" \
    -subj "/CN=WorkHub Internal CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
  chmod 600 "$dir/ca.key"
  echo "สร้าง CA ใหม่: $dir/ca.crt (ติดตั้งไฟล์นี้บนเครื่องผู้ใช้ ดู $dir/README.md)"
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/ext.cnf" <<EOT
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=$san
EOT

openssl req -newkey rsa:2048 -nodes -keyout "$dir/server.key" -out "$tmp/server.csr" \
  -subj "/CN=WorkHub" 2>/dev/null
openssl x509 -req -in "$tmp/server.csr" -CA "$dir/ca.crt" -CAkey "$dir/ca.key" -CAcreateserial \
  -out "$dir/server.crt" -days 730 -sha256 -extfile "$tmp/ext.cnf" 2>/dev/null
# Keys are for this server only. (nginx's master process runs as root in the
# container and reads the key before dropping privileges, so 600 is enough.)
chmod 600 "$dir/server.key" "$dir/ca.key"

echo "สร้าง server.crt แล้ว (ใช้ได้ ~2 ปี) สำหรับ: $san"
