#!/bin/sh
set -eu
mkdir -p /www
echo "$LABEL" >/www/index.html
exec httpd -f -p 0.0.0.0:8080 -h /www
