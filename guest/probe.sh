#!/bin/sh
set -eu
mkdir -p /www
echo "$LABEL" >/www/index.html
if [ -n "${CALLBACK:-}" ]; then
    wget -T 8 -qO- "$CALLBACK/$LABEL" >/dev/null
fi
exec httpd -f -p 0.0.0.0:8080 -h /www
