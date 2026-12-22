#!/usr/bin/env python3
"""Validate the opt-in by-service object layout on the object-store charts."""

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "speedscale.byoc.prefix"
# The Azure exporter rewrites digits in service names unless the template formats the time itself.
AZURE_FORMAT = (
    "{{$t := (getLogRecord . 0 0 0).ObservedTimestamp.AsTime.UTC}}"
    '{{with getResourceLogAttr . 0 "speedscale.byoc.prefix"}}byoc/{{.}}/'
    '{{$t.Format "year=2006/month=01/day=02/hour=15/minute=04/logs_15_04_05.000000000"}}_{{$.LogRecordCount}}.json'
    '{{else}}{{$t.Format "2006/01/02/logs_15_04_05.json"}}{{end}}'
)


def template(chart, *settings):
    args = [value for setting in settings for value in ("--set", setting)]
    return subprocess.run(["helm", "template", "test", str(ROOT / "charts" / chart), *args], capture_output=True, text=True)


def collector(chart, *settings):
    rendered = template(chart, *settings)
    assert rendered.returncode == 0, rendered.stderr
    objects = [item for item in yaml.safe_load_all(rendered.stdout) if item]
    return yaml.safe_load(next(item["data"]["otel.yaml"] for item in objects if "otel.yaml" in item.get("data", {})))


for chart in ("fluentbit-s3", "gcs", "azureblob"):
    assert "speedscale" not in str(collector(chart)), f"{chart}: the layout must be off by default"
    # helm upgrade --reuse-values renders without the new default values.
    assert template(chart, "byServiceLayout=null").stdout == template(chart).stdout
    config = collector(chart, "byServiceLayout.enabled=true")
    assert config == collector(chart, "byServiceLayout.timeout=null", "byServiceLayout.sendBatchSize=null", "byServiceLayout.metadataCardinalityLimit=null", "byServiceLayout.enabled=true")
    protocols = config["receivers"]["otlp"]["protocols"]
    assert protocols["grpc"]["include_metadata"] and protocols["http"]["include_metadata"]
    batch = config["processors"]["batch"]
    assert batch["metadata_keys"] == ["x-speedscale-byoc-prefix"]
    assert batch["timeout"] == "30s"
    assert collector(chart, "byServiceLayout.enabled=true", "byServiceLayout.timeout=10s")["processors"]["batch"]["timeout"] == "10s"
    # proxymock widens a time range by 1 minute to find late objects.
    for timeout in ("60s", "1m", "60000ms", "500ms"):
        assert template(chart, "byServiceLayout.enabled=true", f"byServiceLayout.timeout={timeout}").returncode == 0, f"{chart}: {timeout}"
    for timeout in ("61s", "2m", "5m", "60001ms", "1h"):
        assert template(chart, "byServiceLayout.enabled=true", f"byServiceLayout.timeout={timeout}").returncode != 0, f"{chart}: {timeout}"
    limiter = config["processors"]["memory_limiter"]
    assert limiter["limit_percentage"] == 75 and "limit_mib" not in limiter, f"{chart}: the limiter must follow the pod memory"
    assert batch["metadata_cardinality_limit"] > 1000
    exporters = config["exporters"]
    if chart == "fluentbit-s3":
        assert exporters["awss3"]["resource_attrs_to_s3"] == {"s3_prefix": PREFIX}
        uploader = exporters["awss3"]["s3uploader"]
        assert uploader["s3_base_prefix"] == "byoc" and "s3_prefix" not in uploader
        assert uploader["s3_partition_timezone"] == "UTC" and uploader["compression"] == "gzip"
    elif chart == "gcs":
        assert exporters["google_cloud_storage"]["resource_attrs_to_gcs"] == {"prefix": PREFIX}
        assert exporters["google_cloud_storage"]["bucket"]["compression"] == "gzip"
    else:
        assert exporters["azure_blob"]["compression"] == "gzip"
        assert exporters["azure_blob"]["blob_name_format"] == {
            "template_enabled": True, "time_parser_enabled": False, "logs_format": AZURE_FORMAT,
        }

assert template("fluentbit-s3", "byServiceLayout.enabled=true", "layout.enabled=true").returncode != 0
print("validated by-service layout on 3 object-store charts")
