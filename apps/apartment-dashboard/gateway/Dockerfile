# Context is the allowlisted release produced by scripts.display_image, never the checkout.
ARG BASE=scratch
FROM ${BASE} AS runtime
RUN rm -rf /usr/local/bin/pip /usr/local/bin/pip[0-9]* \
           /usr/local/lib/python3.13/site-packages/pip \
           /usr/local/lib/python3.13/site-packages/pip-*.dist-info \
           /usr/local/lib/python3.13/ensurepip

# The layout scripts and CA updater require /bin/sh. Keep their installed data
# packages as explicit roots, alongside the base's Python runtime dependencies.
RUN apk --no-network add alpine-baselayout-data ca-certificates-bundle \
 && apk --no-network del alpine-baselayout ca-certificates busybox-binsh ssl_client busybox \
 && python -B - <<'PY'
from pathlib import Path

# BusyBox generates applet links at install time; apk does not own these links.
busybox = Path('/bin/busybox')
for directory in ('/bin', '/sbin', '/usr/bin', '/usr/sbin'):
    for link in Path(directory).glob('*'):
        if link.is_symlink() and link.readlink() == busybox:
            link.unlink()
PY

# Flatten the cleaned filesystem, including Alpine's package database, so the
# delivered layers contain neither vendored pip dependencies nor its seed wheel.
FROM scratch
COPY --from=runtime / /
ENV PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8
WORKDIR /opt/display
COPY --chown=10001:10001 app/ ./
USER 10001:10001
ENTRYPOINT ["python", "-EsB", "-m", "scripts.display_gateway"]
