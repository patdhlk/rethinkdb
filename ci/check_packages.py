#!/usr/bin/env -S uv run --script
# /// script
# requires-python = "==3.11.*"
# dependencies = ["rethinkdb==2.4.10.post1"]
# ///
"""Check that a package can replace the official 2.4.4 on a machine, and back.

Run with: uv run --locked ci/check_packages.py deb FILE --expect-version VERSION
      or: uv run --locked ci/check_packages.py image NAME --expect-version VERSION
Runs on the Docker host. The packages are installed in clean containers, so that
a missing dependency is noticed.
"""
import argparse
import hashlib
import json
import os
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

import smoke
from smoke import expect_equal, r

BASE_IMAGE = "debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c"
OFFICIAL_IMAGE = "rethinkdb:2.4.4-bookworm-slim@sha256:f8d398858e302959d350766eb940df4976359f5e3f49d4cc079625ad218eb916"
OFFICIAL_VERSION = "2.4.4~0bookworm"
OFFICIAL_URL = ("https://download.rethinkdb.com/repository/debian-bookworm/pool/r/rethinkdb/"
                "rethinkdb_2.4.4~0bookworm_%s.deb")
OFFICIAL_SHA256 = {
    "amd64": "6de377de369f7f4a2a72ef901fe69eaafccfdb6ccd8b698d2f6f6085ba3358bc",
    "arm64": "6af48c0fd656eb7fb1265a38f47d7c008da05ec6ebb7048a8ce99caf741fb573",
}
PASSWORD = "machine secret"
START_TIMEOUT = 60
LICENCES_EXIST = "zcat -f /usr/share/doc/rethinkdb/THIRD-PARTY-LICENSES.txt* | grep -q Boost"


def docker(*args, check=True, stdin=""):
    result = subprocess.run(["docker", *args], input=stdin,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if check and result.returncode != 0:
        raise RuntimeError("docker %s failed with code %d:\n%s"
                           % (" ".join(args), result.returncode, result.stdout))
    return result.stdout.strip()


class Container:
    """A running container whose driver port is reachable from this machine."""
    def __init__(self, *run_args):
        self.name = "rdb-check-" + uuid.uuid4().hex[:12]
        self.run_args = run_args

    def __enter__(self):
        try:
            docker("run", "-d", "--name", self.name, "-p", "127.0.0.1::28015",
                   "--ulimit", "nofile=1024:1048576", *self.run_args)
            self.port = int(docker("port", self.name, "28015/tcp").rsplit(":", 1)[1])
        except BaseException:
            self.remove()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            print(docker("logs", "--tail", "40", self.name, check=False), flush=True)
        self.remove()

    def remove(self):
        docker("rm", "-f", "-v", self.name, check=False)

    def sh(self, command):
        return docker("exec", "-e", "DEBIAN_FRONTEND=noninteractive", self.name,
                      "sh", "-ec", command)

    def connect(self, ca, password=PASSWORD):
        """Connect over TLS. Wait for the server, but not after a wrong password."""
        deadline = time.monotonic() + START_TIMEOUT
        while True:
            try:
                return r.connect(host="localhost", port=self.port, password=password,
                                 ssl={"ca_certs": ca}, timeout=30)
            except r.errors.ReqlAuthError:
                raise
            except r.errors.ReqlDriverError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)


def expect_wrong_password_is_refused(container, ca):
    try:
        container.connect(ca, password="wrong").close()
    except r.errors.ReqlAuthError:
        return
    raise AssertionError("a wrong password was accepted")


def expect_running_version(conn, version):
    """Ask the server process itself: the old one could still be running."""
    process = r.db("rethinkdb").table("server_status").nth(0)["process"].run(conn)
    expect_equal(["rethinkdb", version], process["version"].split()[:2])


def expect_state(container, ca, version, rows):
    with container.connect(ca) as conn:
        expect_running_version(conn, version)
        smoke.wait_for_table(conn)
        smoke.expect_rows(conn, rows)
    expect_wrong_password_is_refused(container, ca)


def fill(conn):
    smoke.create_indexed_table(conn)
    smoke.insert_range(conn, 0, smoke.ROWS)


def add_rows(container, ca):
    with container.connect(ca) as conn:
        smoke.insert_range(conn, smoke.ROWS, smoke.ROWS)


def download_official(directory):
    arch = docker("run", "--rm", BASE_IMAGE, "dpkg", "--print-architecture").splitlines()[-1]
    with urllib.request.urlopen(OFFICIAL_URL % arch, timeout=120) as response:
        data = response.read()
    expect_equal(OFFICIAL_SHA256[arch], hashlib.sha256(data).hexdigest())
    with open(os.path.join(directory, "official.deb"), "wb") as f:
        f.write(data)


# Debian's tools only start and stop services if an init system runs.
MACHINE_IMAGE = "rdb-check-machine"
MACHINE_DOCKERFILE = """FROM %s
RUN rm -f /etc/dpkg/dpkg.cfg.d/docker
RUN apt-get update && apt-get install -y --no-install-recommends systemd-sysv && rm -f /usr/sbin/policy-rc.d
CMD ["/sbin/init"]
""" % BASE_IMAGE

INSTANCE = """bind=all
driver-tls-key=/etc/rethinkdb/key.pem
driver-tls-cert=/etc/rethinkdb/cert.pem
"""


def check_deb(args, tmp):
    download_official(tmp)
    ca, _ = smoke.make_certificate(tmp)
    with open(os.path.join(tmp, "machine.conf"), "w") as f:
        f.write(INSTANCE)

    docker("build", "-q", "-t", MACHINE_IMAGE, "-", stdin=MACHINE_DOCKERFILE)
    with Container("-v", tmp + ":/files:ro", "-v", os.path.abspath(args.deb) + ":/new.deb:ro",
                   "--privileged", "--cgroupns=private", "--tmpfs", "/run", "--tmpfs", "/run/lock",
                   MACHINE_IMAGE) as container:
        # Fails with "degraded" if some unit cannot work in a container, which is fine.
        container.sh("systemctl is-system-running --wait || true; apt-get update -q")
        container.sh("apt-get install -y -q /files/official.deb")
        container.sh("cp /files/*.pem /etc/rethinkdb; chown rethinkdb /etc/rethinkdb/*.pem;"
                     "cp /files/machine.conf /etc/rethinkdb/instances.d;"
                     "/etc/init.d/rethinkdb start")
        with container.connect(ca, password="") as conn:
            expect_running_version(conn, OFFICIAL_VERSION)
            r.db("rethinkdb").table("users").get("admin").update(
                {"password": PASSWORD}).run(conn)
            fill(conn)

        ranking = "dpkg --compare-versions \"$(dpkg-deb -f /new.deb Version)\" gt '%s'"
        if args.expect_version != OFFICIAL_VERSION:
            container.sh(ranking % OFFICIAL_VERSION)
        container.sh("apt-get install -y -q /new.deb")
        container.sh(LICENCES_EXIST)
        # Nobody restarts the service here: the package has to do it.
        expect_state(container, ca, args.expect_version, smoke.ROWS)
        expect_equal(INSTANCE.strip(), container.sh("cat /etc/rethinkdb/instances.d/machine.conf"))
        add_rows(container, ca)
        print("OK upgrade", flush=True)

        container.sh("apt-get install -y -q --allow-downgrades /files/official.deb")
        expect_state(container, ca, OFFICIAL_VERSION, 2 * smoke.ROWS)
        print("OK downgrade", flush=True)


# Like the start scripts on machines: the password option only works on a new directory.
START_SCRIPT = """#!/bin/sh
set -eu
if [ ! -e /data/rethinkdb_data/metadata ]; then
    set -- --initial-password "$(cat /files/password)"
fi
exec rethinkdb --directory /data/rethinkdb_data --bind all --no-update-check \\
    --driver-tls-key /files/key.pem --driver-tls-cert /files/cert.pem \\
    --http-tls-key /files/key.pem --http-tls-cert /files/cert.pem "$@"
"""
IMAGE_SETTINGS = ("User", "Cmd", "Entrypoint", "ExposedPorts", "Volumes", "WorkingDir", "StopSignal")


def image_settings(image):
    config = json.loads(docker("image", "inspect", "--format", "{{json .Config}}", image))
    return {name: config.get(name) or None for name in IMAGE_SETTINGS}


def stop(container):
    """Stop it as Docker does. After ten seconds Docker kills the server: code 137."""
    docker("stop", "--time", "10", container.name)
    expect_equal("0", docker("inspect", "--format", "{{.State.ExitCode}}", container.name))


def expect_changefeed(container, ca):
    with container.connect(ca) as feed_conn, container.connect(ca) as conn:
        smoke.create_table(conn, "feed")
        feed = r.table("feed").changes().run(feed_conn)
        r.table("feed").insert({"id": 1}).run(conn)
        expect_equal({"id": 1}, feed.next(wait=10)["new_val"])
        feed.close()


def check_image(args, tmp):
    docker("pull", "-q", OFFICIAL_IMAGE)
    expect_equal(image_settings(OFFICIAL_IMAGE), image_settings(args.image))
    print("OK settings", flush=True)

    # The plain command, without a start script.
    with Container(args.image) as container:
        container.sh(LICENCES_EXIST)
        deadline = time.monotonic() + START_TIMEOUT
        while "Server ready" not in docker("logs", container.name):
            if time.monotonic() > deadline:
                raise AssertionError("the server did not get ready")
            time.sleep(0.5)
        stop(container)
    print("OK default command", flush=True)

    ca, _ = smoke.make_certificate(tmp)
    for name, content in (("start.sh", START_SCRIPT), ("password", PASSWORD)):
        with open(os.path.join(tmp, name), "w") as f:
            f.write(content)
    os.chmod(os.path.join(tmp, "start.sh"), 0o755)
    volume = "rdb-check-" + uuid.uuid4().hex[:12]
    run_args = ("-v", volume + ":/data", "-v", tmp + ":/files:ro")
    try:
        with Container(*run_args, OFFICIAL_IMAGE, "/files/start.sh") as container:
            with container.connect(ca) as conn:
                fill(conn)
            expect_state(container, ca, OFFICIAL_VERSION, smoke.ROWS)
            stop(container)
        with Container(*run_args, args.image, "/files/start.sh") as container:
            expect_state(container, ca, args.expect_version, smoke.ROWS)
            for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
                smoke.expect_tls_greeting(container.port, ca, version)
            expect_changefeed(container, ca)
            add_rows(container, ca)
            stop(container)
        print("OK upgrade", flush=True)
        with Container(*run_args, OFFICIAL_IMAGE, "/files/start.sh") as container:
            expect_state(container, ca, OFFICIAL_VERSION, 2 * smoke.ROWS)
            stop(container)
        print("OK downgrade", flush=True)
    finally:
        docker("volume", "rm", "-f", volume, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    deb = commands.add_parser("deb")
    deb.add_argument("deb")
    deb.add_argument("--expect-version", required=True)
    deb.set_defaults(check=check_deb)
    image = commands.add_parser("image")
    image.add_argument("image")
    image.add_argument("--expect-version", required=True)
    image.set_defaults(check=check_image)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="rdb-check-") as tmp:
        args.check(args, os.path.realpath(tmp))


if __name__ == "__main__":
    sys.exit(main())
