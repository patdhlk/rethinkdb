#!/usr/bin/env -S uv run --script
# /// script
# requires-python = "==3.11.*"
# dependencies = ["rethinkdb==2.4.10.post1"]
# ///
"""End-to-end checks against a real RethinkDB server binary.

Run with: uv run --locked ci/smoke.py BINARY. Also needs the openssl command.
Python stays below 3.12, which removed ssl.match_hostname; the driver uses it.
"""
import argparse
import concurrent.futures
import contextlib
import gzip
import http.server
import json
import os
import re
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback

from rethinkdb import RethinkDB

r = RethinkDB()

HOST = "127.0.0.1"
DEFAULT_PORTS = (28015, 29015, 8080)
START_TIMEOUT = 45
STOP_TIMEOUT = 30
# The driver and cluster ports are 1000 apart, so all offsets must span less than
# that. Low offsets also stay below the ephemeral port range.
PORTS_PER_CHECK = 50
ROWS = 1000


def free_port_offset(first):
    # Each check searches its own range, so parallel checks cannot collide.
    for offset in range(first, first + PORTS_PER_CHECK, 7):
        with contextlib.ExitStack() as stack:
            try:
                for port in DEFAULT_PORTS:
                    sock = stack.enter_context(socket.socket())
                    sock.bind((HOST, port + offset))
            except OSError:
                continue
            return offset
    raise RuntimeError("no free port range")


class Skip(Exception):
    pass


class Server:
    def __init__(self, args, directory, extra_args=(), binary=None):
        self.binary = binary or args.binary
        self.first_offset = args.first_offset
        self.directory = directory
        self.extra_args = list(extra_args)
        self.log_path = directory + ".log"
        self.killed = False

    def __enter__(self):
        offset = free_port_offset(self.first_offset)
        self.port = DEFAULT_PORTS[0] + offset
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        with open(self.log_path, "ab") as log:
            self.process = subprocess.Popen(
                [self.binary, "--directory", self.directory, "--bind", HOST,
                 "--port-offset", str(offset)] + self.extra_args,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=flags)
        try:
            self.wait_until_listening()
        except BaseException:
            self.kill()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.kill()
        elif not self.killed:
            if self.process.poll() is not None:
                raise RuntimeError("server died with code %d" % self.process.returncode)
            self.stop()

    def wait_until_listening(self):
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("server exited with code %d" % self.process.returncode)
            try:
                socket.create_connection((HOST, self.port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("server did not start listening")

    def connect(self, **kwargs):
        kwargs.setdefault("host", HOST)
        return r.connect(port=self.port, timeout=30, **kwargs)

    def stop(self):
        self.process.send_signal(
            signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        try:
            self.process.wait(timeout=STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            self.kill()
            raise RuntimeError("server did not stop cleanly")
        # Windows is exempt: its exit code after CTRL_BREAK is not established.
        if os.name != "nt" and self.process.returncode != 0:
            raise RuntimeError("server stopped with code %d" % self.process.returncode)

    def kill(self):
        self.killed = True
        self.process.kill()
        self.process.wait()


def expect_equal(expected, actual):
    if expected != actual:
        raise AssertionError("expected %r, got %r" % (expected, actual))


def create_table(conn, name="t"):
    r.table_create(name).run(conn)
    r.table(name).wait(timeout=60).run(conn)


def wait_for_table(conn, name="t"):
    r.table(name).wait(timeout=60).run(conn)


def make_row(i):
    # Values over 250 bytes are stored in separate blocks, so include some.
    return {"id": i, "negated": -i, "payload": "%d-" % i + "x" * (5000 if i % 50 == 0 else 100)}


def create_indexed_table(conn):
    create_table(conn)
    r.table("t").index_create("negated").run(conn)
    r.table("t").index_wait("negated").run(conn)


def insert_range(conn, start, count):
    result = r.table("t").insert(
        [make_row(i) for i in range(start, start + count)]).run(conn)
    expect_equal(count, result["inserted"])


def expect_rows(conn, count):
    """Check every document, read through the primary and the secondary index."""
    r.table("t").index_wait("negated").run(conn)
    expected = [make_row(i) for i in range(count)]
    for index, rows in (("id", expected), ("negated", expected[::-1])):
        actual = list(r.table("t").order_by(index=index).run(conn))
        expect_equal(count, len(actual))
        for want, got in zip(rows, actual):
            expect_equal(want, got)


def version_output(binary):
    return subprocess.run([binary, "--version"], stdout=subprocess.PIPE,
                          check=True, timeout=60).stdout.decode("utf-8", "replace")


def check_version(args, tmp):
    output = version_output(args.binary)
    if not re.search(r"rethinkdb %s\s" % re.escape(args.expect_version), output):
        raise AssertionError("expected version %s, got %r" % (args.expect_version, output))


def check_libraries(args, tmp):
    lines = [line for line in version_output(args.binary).splitlines()
             if line.startswith("Libraries: ")]
    expect_equal(1, len(lines))
    print(lines[0], flush=True)
    if args.expect_libraries:
        expect_equal("Libraries: " + args.expect_libraries, lines[0])


def check_restart(args, tmp):
    directory = os.path.join(tmp, "data")
    with Server(args, directory) as server, server.connect() as conn:
        create_indexed_table(conn)
        insert_range(conn, 0, ROWS)
        conn.close(noreply_wait=False)
    with Server(args, directory) as server, server.connect() as conn:
        wait_for_table(conn)
        expect_rows(conn, ROWS)


def check_kill(args, tmp):
    directory = os.path.join(tmp, "data")
    acknowledged = []
    with Server(args, directory) as server:
        conn = server.connect()
        create_table(conn)

        def write():
            for i in range(10 ** 9):
                try:
                    result = r.table("t").insert({"id": i}, durability="hard").run(conn)
                except Exception:  # The connection dies with the server.
                    return
                if result.get("inserted") == 1:
                    acknowledged.append(i)

        writer = threading.Thread(target=write, daemon=True)
        writer.start()
        time.sleep(3)
        if server.process.poll() is not None or not writer.is_alive():
            raise AssertionError("server or writer stopped before the kill")
        server.kill()
        writer.join(timeout=60)
        if writer.is_alive():
            raise AssertionError("writer did not notice the kill")
    if len(acknowledged) < 10:
        raise AssertionError("only %d acknowledged writes" % len(acknowledged))
    with Server(args, directory) as server, server.connect() as conn:
        wait_for_table(conn)
        present = set(r.table("t")["id"].coerce_to("array").run(
            conn, array_limit=10 ** 6))
        missing = [i for i in acknowledged if i not in present]
        if missing:
            raise AssertionError("lost %d acknowledged writes, first %d"
                                 % (len(missing), missing[0]))


def check_changefeed(args, tmp):
    with Server(args, os.path.join(tmp, "data")) as server:
        with server.connect() as feed_conn, server.connect() as conn:
            create_table(conn)
            feed = r.table("t").changes().run(feed_conn)
            r.table("t").insert({"id": 1}).run(conn)
            expect_equal({"id": 1}, feed.next(wait=5)["new_val"])
            feed.close()


def check_json(args, tmp):
    with Server(args, os.path.join(tmp, "data")) as server:
        with server.connect() as conn:
            expect_equal("\U0001F600", r.json('"\\ud83d\\ude00"').run(conn))


def check_js_recursion(args, tmp):
    """Runaway JavaScript must fail its query, and leave the server usable."""
    with Server(args, os.path.join(tmp, "data")) as server, server.connect() as conn:
        for _ in range(3):
            try:
                r.js("(function f(x) { x = x + f(x); return x; })(1)").run(conn)
            except r.errors.ReqlError as error:
                print("r.js recursion: %s" % str(error).splitlines()[0], flush=True)
            else:
                raise AssertionError("endless recursion returned a result")
            expect_equal(3, r.js("1 + 2").run(conn))


@contextlib.contextmanager
def web_server(respond, tls_files=None):
    """Serve GET requests with respond(handler), which returns (status, headers, body)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, data = respond(self)
            self.send_response(status)
            for name, value in dict(headers, **{"Content-Length": str(len(data))}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *unused):
            pass

    web = http.server.ThreadingHTTPServer((HOST, 0), Handler)
    if tls_files:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*tls_files)
        web.socket = context.wrap_socket(web.socket, server_side=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        yield "%s://localhost:%d/" % ("https" if tls_files else "http", web.server_port)
    finally:
        web.shutdown()
        web.server_close()


BODY = {"hello": "world"}
JSON_HEADERS = {"Content-Type": "application/json"}


def respond_json(handler):
    return 200, JSON_HEADERS, json.dumps(BODY).encode()


def check_http(args, tmp):
    with web_server(respond_json) as url, Server(args, os.path.join(tmp, "data")) as server:
        with server.connect() as conn:
            expect_equal(BODY, r.http(url).run(conn))


def check_http_encoding(args, tmp):
    """A redirect to a response that is compressed if the server asks for that."""
    encodings = []

    def respond(handler):
        if handler.path == "/":
            return 302, {"Location": "/final"}, b""
        status, headers, data = respond_json(handler)
        encodings.append(handler.headers.get("Accept-Encoding", ""))
        if "gzip" in encodings[-1]:
            return status, dict(headers, **{"Content-Encoding": "gzip"}), gzip.compress(data)
        return status, headers, data

    with web_server(respond) as url, Server(args, os.path.join(tmp, "data")) as server:
        with server.connect() as conn:
            expect_equal(BODY, r.http(url).run(conn))
    print("r.http accepts encodings: %r" % encodings, flush=True)
    # curl on Windows is built without zlib.
    if os.name != "nt" and "gzip" not in encodings[0]:
        raise AssertionError("r.http no longer asks for gzip")


def check_http_tls(args, tmp):
    cert, key = make_certificate(tmp)
    with web_server(respond_json, (cert, key)) as url, \
            Server(args, os.path.join(tmp, "data")) as server, server.connect() as conn:
        try:
            r.http(url).run(conn)
        except r.errors.ReqlNonExistenceError as error:
            print("untrusted certificate: %s" % str(error).splitlines()[0], flush=True)
        else:
            raise AssertionError("r.http accepted an untrusted certificate")
        expect_equal(BODY, r.http(url, verify=False).run(conn))


def make_certificate(tmp, bits=2048):
    key, cert = os.path.join(tmp, "key.pem"), os.path.join(tmp, "cert.pem")
    config = os.path.join(tmp, "openssl.cnf")
    with open(config, "w") as f:
        f.write("[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
                "[dn]\nCN=localhost\n"
                "[ext]\nsubjectAltName=DNS:localhost\nbasicConstraints=CA:TRUE\n")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:%d" % bits, "-nodes",
                    "-days", "2", "-config", config, "-keyout", key, "-out", cert],
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return cert, key


def require_tls_support(args):
    text = subprocess.run([args.binary, "--help"], stdout=subprocess.PIPE, check=True,
                          timeout=60).stdout.decode("utf-8", "replace")
    if "--driver-tls-key" in text:
        return
    # RethinkDB never had TLS for its own ports on Windows (#5592).
    if os.name == "nt":
        raise Skip("this server has no TLS support")
    raise AssertionError("the server was built without TLS support")


def tls_args(cert, key):
    return ["--driver-tls-key", key, "--driver-tls-cert", cert]


def check_tls(args, tmp):
    require_tls_support(args)
    cert, key = make_certificate(tmp)
    with Server(args, os.path.join(tmp, "data"), tls_args(cert, key)) as server:
        with server.connect(host="localhost", ssl={"ca_certs": cert}) as conn:
            expect_equal(1, r.expr(1).run(conn))
        for version in (ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3):
            expect_tls_greeting(server.port, cert, version)


def expect_tls_greeting(port, cert, version):
    """Use exactly this TLS version, and check that the server speaks its protocol."""
    context = ssl.create_default_context(cafile=cert)
    context.minimum_version = context.maximum_version = version
    with socket.create_connection((HOST, port), timeout=30) as raw, \
            context.wrap_socket(raw, server_hostname="localhost") as conn:
        conn.sendall(struct.pack("<L", 0x34c2bdc3))  # protocol V1_0
        greeting = b""
        while not greeting.endswith(b"\0"):
            data = conn.recv(4096)
            if not data:
                raise AssertionError("connection closed after %r" % greeting)
            greeting += data
        expect_equal(True, json.loads(greeting[:-1])["success"])


def require_openssl_3_2(args):
    match = re.search(r"OpenSSL (\d+)\.(\d+)", version_output(args.binary))
    if not match or tuple(map(int, match.groups())) < (3, 2):
        raise Skip("needs OpenSSL 3.2 or later")


def check_tls_weak_ca(args, tmp):
    """The server starts with a weak CA but refuses its clients, so it must warn."""
    require_tls_support(args)
    require_openssl_3_2(args)
    for name, bits, warns in (("weak", 1024, True), ("strong", 2048, False)):
        ca_dir = os.path.join(tmp, name)
        os.mkdir(ca_dir)
        ca, _ = make_certificate(ca_dir, bits)
        cert, key = make_certificate(tmp)
        directory = os.path.join(tmp, name + " data")
        with Server(args, directory, tls_args(cert, key) + ["--driver-tls-ca", ca]):
            pass
        with open(directory + ".log", encoding="utf-8", errors="replace") as f:
            expect_equal(warns, any(ca in line and "2048" in line for line in f))


def check_tls_weak_key(args, tmp):
    require_tls_support(args)
    require_openssl_3_2(args)
    cert, key = make_certificate(tmp, bits=1024)
    directory = os.path.join(tmp, "data")
    try:
        with Server(args, directory, tls_args(cert, key)):
            pass
    except RuntimeError as error:
        if "server exited with code" not in str(error) or str(error).endswith(" 0"):
            raise
    else:
        raise AssertionError("the server accepted a 1024-bit key")
    with open(directory + ".log", encoding="utf-8", errors="replace") as f:
        log = f.read()
    if cert not in log or "2048" not in log:
        raise AssertionError("the server does not say why it refused the key")


def check_password(args, tmp):
    """Password hashes must work in both directions between stock and this build."""
    for name, creator, user in (("old", args.stock_binary, args.binary),
                                ("new", args.binary, args.stock_binary)):
        directory = os.path.join(tmp, name)
        with Server(args, directory, binary=creator) as server, server.connect() as conn:
            r.db("rethinkdb").table("users").insert(
                {"id": "hmi", "password": "secret"}).run(conn)
        with Server(args, directory, binary=user) as server:
            server.connect(user="hmi", password="secret").close()
            try:
                server.connect(user="hmi", password="wrong").close()
            except r.errors.ReqlAuthError:
                pass
            else:
                raise AssertionError("a wrong password was accepted")


def check_rollback(args, tmp):
    directory = os.path.join(tmp, "data")
    with Server(args, directory, binary=args.stock_binary) as server, server.connect() as conn:
        create_indexed_table(conn)
        insert_range(conn, 0, ROWS)
        conn.close()
    with Server(args, directory) as server, server.connect() as conn:
        wait_for_table(conn)
        expect_rows(conn, ROWS)
        insert_range(conn, ROWS, ROWS)
        conn.close()
    with Server(args, directory, binary=args.stock_binary) as server, server.connect() as conn:
        wait_for_table(conn)
        expect_rows(conn, 2 * ROWS)


CHECKS = [
    ("version", check_version, "expect_version"),
    ("libraries", check_libraries, None),
    ("restart", check_restart, None),
    ("kill", check_kill, None),
    ("changefeed", check_changefeed, None),
    ("js_recursion", check_js_recursion, None),
    ("json", check_json, None),
    ("http", check_http, None),
    ("http_encoding", check_http_encoding, None),
    ("http_tls", check_http_tls, None),
    ("tls", check_tls, None),
    ("tls_weak_key", check_tls_weak_key, None),
    ("tls_weak_ca", check_tls_weak_ca, None),
    ("password", check_password, "stock_binary"),
    ("rollback", check_rollback, "stock_binary"),
]

# Otherwise one check's driver port is another check's cluster port.
assert (len(CHECKS) + 1) * PORTS_PER_CHECK <= 1000, "too many checks for the port ranges"


def server_logs(tmp):
    parts = []
    for name in sorted(os.listdir(tmp)):
        if name.endswith(".log"):
            with open(os.path.join(tmp, name), encoding="utf-8", errors="replace") as f:
                parts.append("--- %s (last lines)\n%s" % (name, "".join(f.readlines()[-30:])))
    return "".join(parts)


def run_check(args, index, check):
    """Return the result (OK, SKIP or FAIL) and the details."""
    args = argparse.Namespace(**vars(args), first_offset=(index + 1) * PORTS_PER_CHECK)
    # The space is deliberate: Windows paths often contain one.
    with tempfile.TemporaryDirectory(prefix="rdb smoke ",
                                     ignore_cleanup_errors=True) as tmp:
        try:
            check(args, tmp)
            return "OK", ""
        except Skip as reason:
            return "SKIP", "%s\n" % reason
        except Exception:
            return "FAIL", traceback.format_exc() + server_logs(tmp)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("binary", type=os.path.abspath)
    parser.add_argument("--expect-version")
    parser.add_argument("--expect-libraries",
                        help='for example "OpenSSL 3.5.10, zlib 1.4, curl 8.24.0"')
    parser.add_argument("--stock-binary", type=os.path.abspath,
                        help="official 2.4.x binary for the rollback check")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()

    failures = 0
    futures = {}
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for index, (name, check, required_option) in enumerate(CHECKS):
            if required_option and not getattr(args, required_option):
                print("SKIP %s" % name, flush=True)
                continue
            futures[pool.submit(run_check, args, index, check)] = name
        for future in concurrent.futures.as_completed(futures):
            result, details = future.result()
            failures += result == "FAIL"
            print("%s %s\n%s" % (result, futures[future], details), end="", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
