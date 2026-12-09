#!/usr/bin/env python3
"""Load test for the deployed site, to make the autoscaler add pods.

    python3 deploy/loadtest.py https://136-68-44-8.sslip.io --duration 420 --concurrency 32

Runs CONCURRENCY threads that each request PATH (default: the login page,
which is rendered by Django but calls neither TfL nor the database) over a
kept-alive HTTPS connection, through the public load balancer, for DURATION
seconds. Every 10 seconds it prints the request rate, latency, errors and
which pods answered. The pods are found from /cloud/api/health/, which
reports the pod's hostname.

Watch the autoscaler in another terminal while it runs:

    kubectl -n disruptionpal get hpa web --watch
    kubectl -n disruptionpal get pods -l app=disruptionpal-web --watch

Needs only the Python standard library.
"""

import argparse
import http.client
import json
import os
import ssl
import threading
import time
import urllib.parse
from collections import Counter

HEALTH_PATH = "/cloud/api/health/"


def ssl_context():
    ctx = ssl.create_default_context()
    # python.org builds on macOS ship without CA certificates.
    if not ctx.get_ca_certs() and os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.latencies, self.codes, self.pods = [], Counter(), Counter()

    def add(self, code, seconds):
        with self.lock:
            self.codes[code] += 1
            self.latencies.append(seconds)

    def add_pod(self, pod):
        with self.lock:
            self.pods[pod] += 1

    def take(self):
        with self.lock:
            snapshot = self.latencies, self.codes, self.pods
            self.reset()
            return snapshot


def connect(url, ctx):
    cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    kwargs = {"context": ctx} if url.scheme == "https" else {}
    return cls(url.netloc, timeout=15, **kwargs)


def get(conn, path):
    conn.request("GET", path, headers={"User-Agent": "disruptionpal-loadtest"})
    resp = conn.getresponse()
    return resp.status, resp.read()


def worker(url, ctx, path, deadline, stats):
    conn = connect(url, ctx)
    while time.monotonic() < deadline:
        start = time.monotonic()
        try:
            status, _ = get(conn, path)
        except (OSError, http.client.HTTPException) as exc:
            status = type(exc).__name__
            conn.close()
            conn = connect(url, ctx)
        stats.add(status, time.monotonic() - start)


def pod_sampler(url, ctx, deadline, stats):
    """A few health requests a second, to see which pods are serving. Each
    uses a new connection: the load balancer tends to send one connection's
    requests to the same few pods."""
    while time.monotonic() < deadline:
        conn = connect(url, ctx)
        try:
            status, body = get(conn, HEALTH_PATH)
            stats.add_pod(json.loads(body)["instance"] if status == 200 else f"HTTP {status}")
        except (OSError, http.client.HTTPException, ValueError, KeyError) as exc:
            stats.add_pod(type(exc).__name__)
        finally:
            conn.close()
        time.sleep(0.25)


def percentile(sorted_values, p):
    return sorted_values[min(len(sorted_values) - 1, int(len(sorted_values) * p))] if sorted_values else 0.0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_url")
    parser.add_argument("--duration", type=int, default=420, help="seconds (default 420)")
    parser.add_argument("--concurrency", type=int, default=32, help="parallel connections (default 32)")
    parser.add_argument("--path", default="/cloud/login/", help="path to request (default /cloud/login/)")
    parser.add_argument("--interval", type=int, default=10, help="seconds between reports (default 10)")
    args = parser.parse_args()

    url = urllib.parse.urlsplit(args.base_url.rstrip("/"))
    ctx = ssl_context()
    stats = Stats()
    begin = time.monotonic()
    deadline = begin + args.duration

    threads = [threading.Thread(target=worker, args=(url, ctx, args.path, deadline, stats), daemon=True)
               for _ in range(args.concurrency)]
    threads.append(threading.Thread(target=pod_sampler, args=(url, ctx, deadline, stats), daemon=True))
    for t in threads:
        t.start()

    print(f"{args.concurrency} connections to {args.base_url}{args.path} for {args.duration}s", flush=True)
    total, errors, last = 0, 0, begin
    while time.monotonic() < deadline:
        time.sleep(min(args.interval, max(0.0, deadline - time.monotonic())))
        latencies, codes, pods = stats.take()
        now = time.monotonic()
        elapsed, last = max(now - last, 1e-9), now
        latencies.sort()
        bad = sum(n for code, n in codes.items() if code != 200)
        total, errors = total + len(latencies), errors + bad
        print(f"t={now - begin:4.0f}s  {len(latencies) / elapsed:6.1f} req/s  "
              f"p50 {percentile(latencies, 0.5) * 1000:5.0f} ms  p95 {percentile(latencies, 0.95) * 1000:5.0f} ms  "
              f"errors {bad:3d}  pods {len(pods)}: {' '.join(sorted(p.rsplit('-', 1)[-1] for p in pods))}", flush=True)
        if bad:
            print("           non-200:", dict((k, v) for k, v in codes.items() if k != 200), flush=True)

    for t in threads:
        t.join(timeout=20)
    print(f"done: {total} requests, {errors} errors", flush=True)


if __name__ == "__main__":
    main()
