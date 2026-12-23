#!/bin/bash
# Avoid importing the full Python HTTP client on every emulated health check.
set -eu
[[ ${GATEFINCH_DEMO_PORT:-} =~ ^[0-9]{1,5}$ ]]
exec 3<>"/dev/tcp/127.0.0.1/$GATEFINCH_DEMO_PORT"
printf 'GET /ready HTTP/1.0\r\n\r\n' >&3
read -r -t 1 protocol code reason <&3
[[ $protocol == HTTP/1.[01] && $code == 204 ]]
