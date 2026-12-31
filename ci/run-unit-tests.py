#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Run every gtest test in its own process and compare failures to a baseline.

Separate processes mean one crash or hang cannot hide the remaining tests.
Exit codes: 0 no new failures, 1 new failures, 2 the tests could not be listed.
"""
import argparse
import concurrent.futures
import os
import signal
import subprocess
import sys
import tempfile

OUTPUT_TAIL_LINES = 40


def parse_test_list(text):
    tests = []
    suite = None
    for line in text.splitlines():
        entry = line.split("#", 1)[0].rstrip()
        if not entry:
            continue
        if entry.startswith("  "):
            if suite is not None:
                tests.append(suite + entry.strip())
        else:
            suite = entry if entry.endswith(".") else None
    return tests


def parse_baseline(text):
    entries = (line.split("#", 1)[0].strip() for line in text.splitlines())
    return {entry for entry in entries if entry}


def compare(failed, baseline):
    """Return (new_failures, now_passing)."""
    return failed - baseline, baseline - failed


def kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def run_test(binary, name, timeout):
    """Return None if the test passed, otherwise a (reason, output) pair."""
    # A file rather than a pipe: leftover worker processes cannot block us.
    # Own working directory: some tests write files with fixed names there.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cwd, \
            tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [binary, "--gtest_filter=" + name], cwd=cwd, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        try:
            code = process.wait(timeout=timeout)
            if code == 0:
                return None
            reason = "exit code %d" % code
        except subprocess.TimeoutExpired:
            kill_tree(process)
            reason = "timed out after %g s" % timeout
        log.seek(0)
        output = log.read().decode("utf-8", "replace").splitlines()
        return reason, "\n".join(output[-OUTPUT_TAIL_LINES:])


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("binary")
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--retry", action="append", default=[], metavar="SUITE.TEST",
                        help="run this test once more, alone, if it fails (repeatable)")
    args = parser.parse_args()

    binary = os.path.abspath(args.binary)
    with open(args.baseline, encoding="utf-8") as f:
        baseline = parse_baseline(f.read())

    listing = subprocess.run([binary, "--gtest_list_tests"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, timeout=args.timeout)
    tests = parse_test_list(listing.stdout.decode("utf-8", "replace"))
    if listing.returncode != 0 or not tests:
        print("error: no tests found (exit code %d)" % listing.returncode)
        return 2

    failed = set()
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        results = pool.map(lambda name: run_test(binary, name, args.timeout), tests)
        for name, result in zip(tests, results):
            if result is None:
                continue
            failed.add(name)
            label = "KNOWN" if name in baseline else "FAIL"
            print("%s %s (%s)" % (label, name, result[0]), flush=True)
            if name not in baseline:
                print(result[1], flush=True)

    # Only now, so that no other test competes for the processor.
    for name in sorted(failed.intersection(args.retry)):
        result = run_test(binary, name, args.timeout)
        if result is None:
            failed.remove(name)
            print("RETRIED %s: passed" % name, flush=True)
        else:
            print("RETRIED %s: failed again (%s)" % (name, result[0]), flush=True)
            print(result[1], flush=True)

    new_failures, now_passing = compare(failed, baseline)
    for name in sorted(now_passing):
        print("NOW PASSING " + name)
    print("%d tests, %d failed, %d new" % (len(tests), len(failed), len(new_failures)))
    for name in sorted(new_failures):
        print("NEW FAILURE " + name)
    return 1 if new_failures else 0


if __name__ == "__main__":
    sys.exit(main())
