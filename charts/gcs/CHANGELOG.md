# Changelog

## [1.5.0] - 2026-12-31

- Upgrade the collector to digest-pinned 0.167.0, which clears the critical and high image scan findings in 0.160.0.

## [1.4.0] - 2026-12-18

- Add `byServiceLayout.enabled`, off by default, to write one service per object under `namespace=<namespace>/app=<service>/`. It needs Forwarder `v2.5.1677` or later with `otel_byoc_prefix: true` on the exporter for this collector.

## [1.3.0] - 2026-09-22

- Add Secret-backed service-account keys and Workload Identity Federation for self-hosted Kubernetes, with separate collector and reader credentials.

## [1.2.0] - 2026-09-22

- Make the persistent delivery queue optional and disabled by default so installations do not require a PersistentVolumeClaim.
- Set `delivery.persistence.enabled=true` before upgrading from 1.1.0 to retain its PVC-backed queue.

## [1.1.0] - 2026-09-17

- Add a persistent queue with indefinite archive retries, rollout checksums, pod hardening, and restricted OTLP ingress.

## [1.0.0] - 2026-09-16

- Split the native GCS archive and reader from the former combined GCS and Datadog chart.
- Export only to Google Cloud Storage.
