#!/bin/sh
set -e

DATA_DIR="${DATA_DIR:-/data}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$DATA_DIR"
    chown -R spoolbridge:spoolbridge "$DATA_DIR" 2>/dev/null || true

    if su -s /bin/sh spoolbridge -c "test -w '$DATA_DIR'"; then
        exec setpriv --reuid=spoolbridge --regid=spoolbridge --init-groups "$@"
    else
        echo "[entrypoint] Warning: $DATA_DIR is not writable by spoolbridge after chown; running as root." >&2
        exec "$@"
    fi
fi

exec "$@"
