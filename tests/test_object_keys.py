#!/usr/bin/env python3
"""Check the object keys each object-store collector writes when the Forwarder setting and byServiceLayout disagree.

The pinned collector runs the rendered config and uploads to a local HTTP server that only records object keys.
"""

import json
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATE = r"year=\d{4}/month=\d\d/day=\d\d/hour=\d\d/minute=\d\d/"
SERVICE = r"namespace=shop/app=(cart|pay2go)/"
# For each chart: the key without the layout, then the key with it.
KEYS = {
    "fluentbit-s3": (rf"byoc/{DATE}logs_[^/]+\.json", rf"byoc/{SERVICE}{DATE}logs_[^/]+\.json\.gz"),
    "gcs": (rf"byoc/{DATE}logs_[^/]+", rf"byoc/{SERVICE}{DATE}logs_[^/]+"),
    "azureblob": (r"\d{4}/\d\d/\d\d/logs_\d\d_\d\d_\d\d\.json_\d+", rf"byoc/{SERVICE}{DATE}logs_\d\d_\d\d_\d\d\.\d{{9}}_\d+\.json_\d+\.gz"),
}


class Recorder(BaseHTTPRequestHandler):
    keys = []

    def reply(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path, _, query = self.path.partition("?")
        if self.command == "PUT":
            self.keys.append(urllib.parse.unquote(path).split("/bucket/", 1)[1])
        elif self.command == "POST":
            self.keys.append(urllib.parse.parse_qs(query)["name"][0])
        self.send_response(201 if self.command == "PUT" and "x-ms-version" in self.headers else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    do_GET = do_PUT = do_POST = reply

    def log_message(self, *args):
        pass


def send(port, prefix_setting, observed):
    """Send one request per service, as the Forwarder does with otel_byoc_prefix, or one for both services."""
    def resource(service):
        attributes = {"cluster": "test", "service.name": service}
        if prefix_setting:
            attributes["speedscale.byoc.prefix"] = f"namespace=shop/app={service}"
        return {
            "resource": {"attributes": [{"key": key, "value": {"stringValue": value}} for key, value in attributes.items()]},
            "scopeLogs": [{"logRecords": [{"timeUnixNano": str(observed), "observedTimeUnixNano": str(observed), "body": {"stringValue": service}}]}],
        }

    services = ["cart", "pay2go"]
    for group in [[service] for service in services] if prefix_setting else [services]:
        headers = {"Content-Type": "application/json"}
        if prefix_setting:
            headers["x-speedscale-byoc-prefix"] = f"namespace=shop/app={group[0]}"
        body = json.dumps({"resourceLogs": [resource(service) for service in group]}).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/logs", body, headers)
        deadline = time.time() + 30
        while True:
            try:
                urllib.request.urlopen(request, timeout=5).close()
                break
            except (urllib.error.URLError, ConnectionError):
                if time.time() > deadline:
                    raise
                time.sleep(0.2)


def object_keys(chart, layout, prefix_setting, batches=1):
    """Write batches of each service, 1 ms apart from the start of a second, and return the keys of all uploads."""
    server = ThreadingHTTPServer(("0.0.0.0", 0), Recorder)
    Recorder.keys = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    store = f"http://host.docker.internal:{server.server_port}"
    settings = {
        "fluentbit-s3": [f"s3.endpoint={store}", "s3.forcePathStyle=true", "s3.bucket=bucket"],
        "gcs": ["gcs.bucket=bucket"],
        "azureblob": ["azure.container=bucket"],
    }[chart]
    if layout:
        settings += ["byServiceLayout.enabled=true", "byServiceLayout.timeout=1s", "byServiceLayout.sendBatchSize=1"]
    environment = {
        "fluentbit-s3": ["AWS_ACCESS_KEY_ID=validation", "AWS_SECRET_ACCESS_KEY=validation"],
        "gcs": [f"STORAGE_EMULATOR_HOST={store}"],
        "azureblob": [f"AZURE_BLOB_URL={store}/validation", f"AZURE_CONNECTION_STRING=DefaultEndpointsProtocol=http;AccountName=validation;AccountKey=dmFsaWRhdGlvbg==;BlobEndpoint={store}/validation"],
    }[chart]
    rendered = subprocess.check_output(
        ["helm", "template", "keys", str(ROOT / "charts" / chart), *[arg for value in settings for arg in ("--set", value)]], text=True,
    )
    objects = [item for item in yaml.safe_load_all(rendered) if item]
    config = next(item["data"]["otel.yaml"] for item in objects if "otel.yaml" in item.get("data", {}))
    image = next(
        container["image"]
        for item in objects if item["kind"] in ("Deployment", "StatefulSet")
        for container in item["spec"]["template"]["spec"]["containers"] if "opentelemetry-collector" in container["image"]
    )
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "otel.yaml").write_text(config)
        Path(folder, "otel.yaml").chmod(0o644)
        Path(folder).chmod(0o755)
        container = subprocess.check_output(
            ["docker", "run", "-d", "--add-host=host.docker.internal:host-gateway", "-p", "127.0.0.1::4318",
             "--tmpfs", "/var/lib/otel:mode=1777", *[arg for value in environment for arg in ("-e", value)],
             "-v", f"{folder}:/conf:ro", image, "--config=/conf/otel.yaml"], text=True,
        ).strip()
        try:
            port = subprocess.check_output(["docker", "port", container, "4318/tcp"], text=True).split(":")[-1].strip()
            second = time.time_ns() // 10**9 * 10**9
            for batch in range(batches):
                send(port, prefix_setting, second + batch * 10**6)
            # A graceful stop flushes the batch and the queue.
            time.sleep(3)
            subprocess.run(["docker", "stop", "-t", "20", container], check=True, capture_output=True)
            if not Recorder.keys:
                print(subprocess.run(["docker", "logs", container], capture_output=True, text=True).stderr[-3000:])
        finally:
            subprocess.run(["docker", "rm", "-f", container], check=True, capture_output=True)
            server.shutdown()
            server.server_close()
    return sorted(Recorder.keys)


for chart, (plain, by_service) in KEYS.items():
    for layout in (False, True):
        for prefix_setting in (False, True):
            keys = object_keys(chart, layout, prefix_setting)
            print(f"{chart}: byServiceLayout={layout} otel_byoc_prefix={prefix_setting}: {keys}")
            assert keys, "no object was written"
            if layout and prefix_setting:
                assert all(re.fullmatch(by_service, key) for key in keys)
                assert {re.fullmatch(by_service, key)[1] for key in keys} == {"cart", "pay2go"}
            else:
                # The layout compresses objects, which adds an extension on S3 and Azure.
                assert all(re.fullmatch(plain + (r"(\.gz)?" if layout else ""), key) for key in keys)

# Two batches of one service in the same second must not depend on the exporter's random suffix for a unique name.
keys = object_keys("azureblob", True, True, batches=20)
names = {re.sub(r"_\d+\.gz$", "", key) for key in keys if "app=cart" in key}
assert len(names) == 20, f"20 batches gave {len(names)} names: {names}"
assert len({re.search(r"logs_(\d\d_\d\d_\d\d)", name)[1] for name in names}) == 1, "the batches must share one second"
print("azureblob: 20 batches of one service in one second have 20 names without the random suffix")
print("validated object keys on 3 object-store charts")
