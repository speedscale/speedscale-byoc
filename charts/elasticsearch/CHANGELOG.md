# Changelog

## [1.1.0] - 2026-12-31

- Upgrade Elasticsearch and Kibana from 8.14.3 to 8.19.27 and the collector from 0.108.0 to 0.167.0, all pinned by digest. This clears the critical image scan findings.
- Build the Elasticsearch document in the collector, because the newer exporter no longer writes the nested `Resource`, `Attributes` and `Body` objects by default. Saved queries and `es-gather.py` work unchanged.
- Update the bundled dashboard so that Kibana 8.19 can open it.
- Keep dots in header, tag and token names. The old exporter split a header such as `X.Request.Id` into nested objects.
- Upgrading restarts Elasticsearch, which deletes stored traffic because this demo keeps its data in an `emptyDir`. Export anything you need with `es-gather.py` first.

## [1.0.2] - 2026-12-30

- Use a valid Artifact Hub category (`monitoring-logging`) so the chart is listed.

## [1.0.1] - 2026-09-17

- Add collector rollout checksums, pod hardening, and restricted OTLP ingress to the local-demo stack.

## [1.0.0] - 2026-05-28

First public release on Artifact Hub.

### Added
- Complete Verify, Troubleshoot, Upgrade, and Configuration reference sections in README
- ArtifactHub annotations in Chart.yaml
- `examples/operator-values.yaml` with pre-wired forwarder config
- Note on `Resource.cluster` vs `Body.cluster` workaround

### Changed
- Chart name changed from `byoc-elasticsearch` to `elasticsearch` to match multi-chart repo convention
- Source URL updated to `github.com/speedscale/speedscale-byoc`

## [0.1.0] - 2026-04

- Initial chart: Elasticsearch 8.14.3, Kibana 8.14.3, OTel Collector 0.108.0
- NodePorts: ES 30032, Kibana 30033
- Auto-provisions Kibana dashboard via ndjson import
