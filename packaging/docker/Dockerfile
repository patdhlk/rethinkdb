# Unofficial image with the same user, paths, ports and command as the official
# rethinkdb:2.4.4-bookworm-slim. The build context holds only rethinkdb.deb.
FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c

# The base image leaves out most documents, but the licence texts have to stay.
# The upgrade brings security fixes that are newer than the base image.
RUN --mount=type=bind,source=rethinkdb.deb,target=/tmp/rethinkdb.deb \
    echo 'path-include=/usr/share/doc/rethinkdb/*' > /etc/dpkg/dpkg.cfg.d/zz-rethinkdb \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates /tmp/rethinkdb.deb \
    && rm -rf /var/lib/apt/lists/* /var/log/apt /var/log/dpkg.log

ARG VERSION
ARG REVISION
LABEL org.opencontainers.image.title="RethinkDB (unofficial build)" \
      org.opencontainers.image.source="https://github.com/patdhlk/rethinkdb" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.version="$VERSION" \
      org.opencontainers.image.revision="$REVISION"

VOLUME ["/data"]
WORKDIR /data
CMD ["rethinkdb", "--bind", "all"]
EXPOSE 28015 29015 8080
