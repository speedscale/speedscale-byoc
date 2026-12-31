# Changelog

## [1.3.0] - 2026-12-31

- Upgrade the collector to digest-pinned 0.167.0, which clears the critical and high image scan findings in 0.160.0.

## [1.2.1] - 2026-12-30

- Use a valid Artifact Hub category (`storage`) so the chart is listed.

## [1.2.0] - 2026-12-18

- Add `byServiceLayout.enabled`, off by default, to write one service per object under `namespace=<namespace>/app=<service>/`. It needs Forwarder `v2.5.1677` or later with `otel_byoc_prefix: true` on the exporter for this collector.

## [1.1.1] - 2026-10-12

- Document native Azure Blob query/import through proxymock CLI, web, and MCP, including reader authentication and container settings.
- Native reads are available in proxymock v2.5.1169 and later; manual retrieval remains available for older clients.

## [1.1.0] - 2026-09-17

- Upgrade the collector to digest-pinned 0.160.0.
- Add a persistent queue with indefinite archive retries, resource controls, rollout checksums, pod hardening, and restricted OTLP ingress.

## [1.0.0] - 2026-06-02

First public release on Artifact Hub.

### Added
- OTel Collector pipeline shipping RRPair logs to Azure Blob Storage via the
  collector-native `azureblob` exporter (OTLP-JSON blobs, no Fluent Bit).
- Connection-string authentication via an out-of-band K8s Secret.
- Verify, Troubleshoot, Upgrade, and Configuration reference sections in README.
- ArtifactHub annotations in Chart.yaml.

### Notes
- **Pins `otel/opentelemetry-collector-contrib:0.153.0` — newer than the sibling
  charts (0.108.0).** The `azureblob` exporter is alpha and did not ship in the
  otelcol-contrib image until ~v0.153.0, so the 0.108.0 image used by the
  GCS/S3 charts does not contain it (and 0.123.0 fails with
  `unknown type: azureblob`). 0.153.0 is a released tag that includes the
  exporter.
