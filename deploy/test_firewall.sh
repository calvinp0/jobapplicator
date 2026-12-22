#!/usr/bin/env bash
# Tries firewall.nft in a throwaway network of its own; needs Podman, not root.
# Nothing on this computer's real network is touched.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
exec podman unshare unshare --net bash -euo pipefail -c '
  ip link set lo up
  for a in 192.168.1.10 10.0.0.5 172.17.0.1 100.85.1.1 169.254.169.254 1.1.1.1 93.184.216.34; do ip addr add $a/32 dev lo; done
  ip -6 addr add 2001:db8::5/128 dev lo nodad
  nft -D jobapply_uid=1000 -D jobapply_dns=192.168.1.10 -f "$1/firewall.nft"
  nft -D jobapply_uid=1000 -D jobapply_dns=192.168.1.10 -f "$1/firewall.nft"   # loading it again must work
  env -i /usr/bin/python3 -I -c "
import socket,threading
def serve(fam,addr,port=8080):
    s=socket.socket(fam); s.setsockopt(1,2,1)
    if fam==socket.AF_INET6: s.setsockopt(41,26,1)
    s.bind((addr,port)); s.listen()
    while True:
        c,_=s.accept(); c.sendall(b\"ok\"); c.close()
threading.Thread(target=serve,args=(socket.AF_INET6,\"::\"),daemon=True).start()
threading.Thread(target=serve,args=(socket.AF_INET,\"0.0.0.0\",53),daemon=True).start()
serve(socket.AF_INET,\"0.0.0.0\")" & server=$!
  setpriv --reuid 1000 --regid 1000 --clear-groups env -i /usr/bin/python3 -I -c "
import socket
s=socket.socket(); s.setsockopt(1,2,1); s.bind((\"127.0.0.1\",8020)); s.listen()
while True:
    c,_=s.accept(); c.sendall(b\"ok\"); c.close()" & app=$!
  trap "kill $server $app 2>/dev/null" EXIT
  sleep 1
  bad=0
  try() { # who, address, port, expected
    got=$(setpriv --reuid $1 --regid $1 --clear-groups env -i /usr/bin/python3 -I -c "
import socket,sys
try:
    s=socket.create_connection((sys.argv[1],int(sys.argv[2])),3); print(\"open\" if s.recv(2)==b\"ok\" else \"empty\")
except OSError: print(\"blocked\")" "$2" "$3")
    [[ $got == "$4" ]] && mark=ok || { mark=WRONG; bad=1; }
    printf "%-6s user %-5s -> %-17s %s\n" "$mark" "$1" "$2:$3" "$got"
  }
  for a in 127.0.0.1 192.168.1.10 10.0.0.5 172.17.0.1 100.85.1.1 169.254.169.254 2001:db8::5 ::1; do try 1000 $a 8080 blocked; done
  for a in 1.1.1.1 93.184.216.34; do try 1000 $a 8080 open; done
  for a in 127.0.0.1 192.168.1.10 2001:db8::5; do try 1001 $a 8080 open; done
  try 1000 192.168.1.10 53 open   # the resolver
  try 1000 10.0.0.5 53 blocked
  try 1001 127.0.0.1 8020 open   # the tunnel reaching the app
  exit $bad
' _ "$here"
