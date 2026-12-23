#!/usr/bin/with-contenv sh
# with-contenv: image nền dùng s6, không có nó thì mất SUPERVISOR_TOKEN.
set -eu
umask 077
cd /app
exec python3 -m app.main
