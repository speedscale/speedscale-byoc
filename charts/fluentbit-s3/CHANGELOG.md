# Changelog

## [2.4.0] - 2026-12-31

- Upgrade the collector to digest-pinned 0.167.0, which clears the critical and high image scan findings in 0.160.0.

## [2.3.1] - 2026-12-30

- Use a valid Artifact Hub category (`storage`) so the chart is listed.

## [2.3.0] - 2026-12-18

- Add `byServiceLayout.enabled`, off by default, to write one service per object under `namespace=<namespace>/app=<service>/`. It needs Forwarder `v2.5.1677` or later with `otel_byoc_prefix: true` on the exporter for this collector.

## [2.2.2] - 2026-09-30

- Grant the non-root collector access to its persistent queue volume.

## [2.2.1] - 2026-09-21

- Direct GCS users to the native `gcs` chart instead of the deprecated `fluentbit-gcs` chart.

## [2.2.0] - 2026-09-17

- Upgrade the collector to digest-pinned 0.160.0.
- Add a persistent queue with indefinite archive retries, resource controls, rollout checksums, pod hardening, and restricted OTLP ingress.

## [2.1.0] - 2026-06-19

### Added
- Optional workload-aware S3 prefixes under `namespace=<namespace>/app=<appLabel>/...`.
- `_speedscale/byoc-layout.json` manifest upload for proxymock import auto-detection.
- Configurable base S3 prefix via `s3.prefix`.

## [2.0.0] - 2026-06-18

### Changed
- Replaced the Fluent Bit S3 writer with the OTel Collector `awss3` exporter.
- Kept the `fluentbit-s3` chart path for compatibility with existing GitOps references.
- Changed new-install Secret and ServiceAccount defaults to `byoc-s3`.

## [1.0.0] - 2026-05-28

Initial release.

### Added
- OTel Collector + Fluent Bit pipeline shipping RRPair logs to Amazon S3
- Static IAM credentials (Secret) and EKS IRSA support
- Hive-partitioned key format for Athena/Glue compatibility
- Full Verify, Troubleshoot, Upgrade, and Configuration reference documentation
- Athena CREATE TABLE example in README
