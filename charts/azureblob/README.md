# Speedscale BYOC — Azure Blob Storage data-lake

Speedscale captures inbound + outbound traffic in the cluster and ships
RRPair logs through an OpenTelemetry Collector to an **Azure Blob Storage**
container. Use this scenario when you want a durable object-storage archive of
every observed request/response — for compliance retention, downstream
replay/training pipelines, or batch analytics — instead of (or in addition to)
a live query backend like Elasticsearch or Loki.

The collector's native `azure_blob` exporter writes blobs directly to Azure. A persistent in-cluster queue buffers delivery retries; the archive lives in the Blob container.

## proxymock pull support

Native reads use `proxymock import azureblob`, the `pull_byoc_bucket` MCP tool with `storage-provider=azureblob`, or **Azure Blob Storage** in the `proxymock web` traffic source picker. The client queries Azure directly and imports matching traffic into local RRPair files.

**Version requirement:** native Azure reads are available in **proxymock v2.5.1169 and later**. Older clients can upgrade or use [`scripts/azure-gather.py`](../../scripts/azure-gather.py) for manual retrieval. Installing this collector chart alone does not upgrade the proxymock client.

Authenticate on the machine running proxymock with `az login`, an Azure workload identity, or environment credentials supported by [DefaultAzureCredential](https://learn.microsoft.com/en-us/azure/developer/go/sdk/authentication/credential-chains). Grant the reader **Storage Blob Data Reader** on the container. Keep the collector's writer credentials separate.

```sh
az login
proxymock import azureblob \
  --azure-account-url https://mystorageacct.blob.core.windows.net \
  --bucket byoc --from now-1h --to now --service checkout \
  --limit 100 --out proxymock/azure-traffic --output json
```

`--bucket` names the Azure container. This chart writes `YYYY/MM/DD/logs_*` at the container root, so leave `--prefix` unset unless you configured a matching prefix in the exporter. The S3 chart's `byoc/` prefix does not apply, except to blobs written with [`byServiceLayout.enabled`](#one-service-per-object): those start with `byoc/`. Existing time windows, traffic filters, DLP, limits, output formats, and `--follow` apply. A limited viewing sample can omit part of a journey; check completeness before replay.

For connection-string authentication, set `AZURE_STORAGE_CONNECTION_STRING` in the shell before launching proxymock and omit `--azure-account-url`. Store it outside command arguments, Helm values, and source control. Identity authentication uses `--azure-account-url` or `AZURE_STORAGE_ACCOUNT_URL`. Account-URL identity and connection-string settings are mutually exclusive. The URL must be an HTTPS account endpoint without a container path or SAS token.

In `proxymock web`, select **Azure Blob Storage**, enter the container and account URL, and use local Azure credentials. Leave the account URL empty when using a connection string. Azure cluster reader discovery is not supported; credentials come from the machine running proxymock.

For MCP, call `pull_byoc_bucket` with `storage-provider: azureblob`, `bucket: byoc`, and `azure-account-url: https://mystorageacct.blob.core.windows.net`. Credentials remain in the MCP server environment.

## Architecture

```mermaid
flowchart LR
  subgraph Yours[Your infrastructure]
    subgraph K8s[Kubernetes cluster<br/>GKE, EKS, AKS, or self-managed]
      Apps[Application pods]
      Cap[eBPF nettap / sidecar capture]
      Fwd[Speedscale Forwarder<br/>DLP + filter rules]
      OTel[OTel Collector<br/>OTLP gRPC :4317<br/>azureblob exporter]
    end
    ABS[(Azure Blob container<br/>your Azure subscription<br/>OTLP-JSON blobs)]
  end
  SC[Speedscale Cloud<br/>app.speedscale.com]

  Apps --> Cap --> Fwd
  Fwd -->|OTLP gRPC| OTel
  OTel -->|PutBlob| ABS
  Fwd -.->|control plane only:<br/>registration, DLP config| SC
```

This collector channel sends RRPairs to your Azure Blob container. Forwarder exporters are independent: enabling this channel does not disable the Speedscale Cloud exporter or other destinations. The diagram shows the Azure-only capture path after Cloud traffic export has been disabled. Before capture, verify every enabled exporter and its filter/DLP settings using the [data-boundary setup guide](https://docs.speedscale.com/byoc/#before-you-capture).

`charts/grafana/` and `charts/elasticsearch/` (sibling scenarios) are live-query
backends — you see traffic in a dashboard. This scenario is the **archive**
path: data lands as OTLP-JSON blobs in Azure Blob Storage, ready for cheap
long-term retention and batch consumption. It mirrors the `fluentbit-gcs` and
`fluentbit-s3` object-store charts, swapping the `awss3` exporter for
`azureblob`.

## Why pick this over `grafana` or `elasticsearch`?

Pick `azureblob` when:

- You need **durable retention** of every RRPair (compliance, audit, forensic replay) without paying ES/Loki hot-storage prices.
- You want to **feed downstream pipelines** — analytics, ML training corpora, proxymock snapshot generation — from a single canonical blob corpus.
- You want **lifecycle management** (auto-tier to Cool/Archive) that Azure Blob Storage handles natively.

Pick `grafana` or `elasticsearch` when you need an interactive dashboard / live query UI.

The scenarios coexist in their own namespaces; flip the forwarder's
`byoc_azure.otel_endpoint` to switch which one receives traffic.

> **Collector image:** this chart pins OpenTelemetry Collector Contrib `0.160.0` by digest in `values.yaml`. The `azure_blob` exporter is included in that image. Keep the pinned image for the supported reference configuration; validate custom image overrides before deployment.

## Prerequisites

1. **Azure Storage account** in a subscription you control:
   ```bash
   az storage account create \
     --name mystorageacct \
     --resource-group my-rg \
     --location eastus \
     --sku Standard_LRS
   ```

2. **Blob container** to hold the RRPairs:
   ```bash
   az storage container create \
     --name byoc \
     --account-name mystorageacct
   ```

3. **Connection string** for the storage account:
   ```bash
   az storage account show-connection-string \
     --name mystorageacct \
     --resource-group my-rg \
     --query connectionString -o tsv
   # DefaultEndpointsProtocol=https;AccountName=...;AccountKey=...;EndpointSuffix=core.windows.net
   ```

4. **Kubernetes Secret** with the connection string (chart references it; does NOT manage it):
   ```bash
   kubectl create namespace byoc-azureblob
   kubectl -n byoc-azureblob create secret generic byoc-azureblob \
     --from-literal=connectionString='DefaultEndpointsProtocol=https;AccountName=...;AccountKey=...;EndpointSuffix=core.windows.net'
   ```

## Install

```bash
helm repo add speedscale https://speedscale.github.io/operator-helm/
helm repo add speedscale-byoc https://speedscale.github.io/speedscale-byoc/
helm repo update

# Speedscale Operator + Forwarder
helm upgrade --install speedscale-operator speedscale/speedscale-operator \
  -n speedscale --create-namespace \
  --set apiKeySecret=speedscale-apikey \
  --set clusterName=<YOUR_CLUSTER_NAME> \
  --set 'forwarder.exporters.byoc_azure.otel_endpoint=http://otel-collector.byoc-azureblob.svc.cluster.local:4317' \
  --set 'forwarder.exporters.byoc_azure.filter_rule=standard' \
  --set 'forwarder.exporters.byoc_azure.dlp_config_id=standard'

# OTel Collector → Azure Blob Storage
helm upgrade --install byoc-azureblob speedscale-byoc/azureblob \
  -n byoc-azureblob --create-namespace \
  --set azure.url=https://mystorageacct.blob.core.windows.net/ \
  --set azure.container=byoc
```

Annotate a workload to capture its traffic:

```bash
kubectl patch deployment my-app -p '{"spec":{"template":{"metadata":{"annotations":{"capture.speedscale.com/enabled":"true"}}}}}'
```

## Verify

**1. Forwarder is wired**

```bash
kubectl -n speedscale get cm speedscale-forwarder \
  -o jsonpath='{.data.EXPORTERS}' | jq .
```

Expected: JSON with `byoc_azure` and `otel_endpoint` pointing at `byoc-azureblob`.

**2. OTel Collector is receiving logs**

```bash
kubectl -n byoc-azureblob logs deploy/otel-collector --tail=50 | grep -E 'LogsExporter|log_records'
```

Non-zero `log_records` = Forwarder is delivering. Zero = check endpoint and port.

**3. Collector is exporting to Azure Blob**

```bash
kubectl -n byoc-azureblob logs deploy/otel-collector --tail=50 | grep -iE 'azureblob|export|error'
```

Successful exports log without errors. `authentication`/`connection string`
errors point at the Secret; `403` points at the container or account key.

**4. Blobs appear in the container**

```bash
az storage blob list \
  --account-name mystorageacct \
  --container-name byoc \
  --auth-mode login \
  --output table | tail -10
```

New blobs appear within ~30s of traffic flowing. These reader commands require Storage Blob Data Reader on the container; the collector's ability to write does not grant access to your local identity.

**5. Peek at a record**

```bash
az storage blob download \
  --account-name mystorageacct \
  --container-name byoc \
  --auth-mode login \
  --name <blob-name> --file - 2>/dev/null | jq '.resourceLogs[0]' | head
```

## Troubleshoot

**`EXPORTERS` is null or missing `byoc_azure`**

Values weren't applied. Ensure you passed `forwarder.exporters.byoc_azure.*` on `helm upgrade`, then restart the operator: `kubectl -n speedscale rollout restart deploy/speedscale-operator`. The operator gives the Forwarder its exporters only when the operator starts, so a Forwarder restart alone changes nothing.

**OTel Collector not receiving records**

- Port must be **4317** (gRPC). `4318` is the HTTP port — wrong for the Forwarder's gRPC dial.
- Namespace in the endpoint must match where you installed the chart.

**`http://` prefix required on `otel_endpoint`**

Always use `http://otel-collector.<namespace>.svc.cluster.local:4317`, not a bare `host:port`.

**Unknown exporter `azureblob` / collector crashloops on startup**

Use the digest-pinned OpenTelemetry Collector Contrib `0.160.0` image from `values.yaml`. A custom collector build or older image can omit the `azure_blob` exporter. The chart's earlier 1.0.0 release used 0.153.0; it is not the current default.

**Authentication errors**

The exporter authenticates from the connection string. Confirm the Secret
`byoc-azureblob` has a `connectionString` key whose value is the full
`DefaultEndpointsProtocol=...;AccountName=...;AccountKey=...;EndpointSuffix=...`
string (not just the account key).

**`403` / authorization failed**

- Confirm the container exists and matches `azure.container` exactly (case-sensitive).
- Confirm the `AccountKey` in the connection string is current — rotated keys invalidate old connection strings.

**No blobs appearing after several minutes**

Check collector logs for export errors. If logs show successful exports but
blobs don't appear, verify `azure.container` matches the real container name and
the connection string's `AccountName` matches `azure.url`.

## Upgrade

Give the upgrade the values that you set at install. Helm keeps them with the release:

```bash
helm repo update speedscale-byoc
helm get values byoc-azureblob -n byoc-azureblob -o yaml > values.yaml
helm upgrade byoc-azureblob speedscale-byoc/azureblob -n byoc-azureblob -f values.yaml
```

Do not use `--reuse-values`. It keeps every value of the installed chart version, so the release keeps old defaults such as the collector image, and values that later chart versions added are missing. An upgrade from chart version `1.0.0` then fails the schema check.

Blobs already in Azure Blob Storage are unaffected by chart upgrades. Check the [CHANGELOG](CHANGELOG.md) for breaking changes and keep the collector image pinned by the chart.

## One service per object

By default an object holds records of several services, so a reader must download objects to learn which services had traffic. Two settings together write one service per object and name the service in the object key:

```text
byoc/namespace=<namespace>/app=<service>/year=YYYY/month=MM/day=DD/hour=HH/minute=mm/logs_*.gz
```

A bucket listing then shows every namespace and service, and when each had traffic, with no downloads.

**Step 1: turn on one export per service in the Forwarder.** Set `otel_byoc_prefix` on this collector's exporter, in the values of the `speedscale-operator` chart. It needs Forwarder `v2.5.1677` or later.

```yaml
forwarder:
  exporters:
    byoc_azure:
      otel_endpoint: http://otel-collector.byoc-azureblob.svc.cluster.local:4317
      filter_rule: standard
      dlp_config_id: standard
      otel_byoc_prefix: true
```

The operator gives the Forwarder its exporters only when the operator starts. Restart the operator after the change, unless the same upgrade also changes the operator version:

```bash
kubectl -n speedscale rollout restart deploy/speedscale-operator
```

Then check that the output of this command has `"otel_byoc_prefix": true`:

```bash
kubectl -n speedscale get cm speedscale-forwarder -o jsonpath='{.data.EXPORTERS}' | jq .byoc_azure
```

A namespaced install uses `namespaced.forwarder.exporters` and needs no restart command.

**Step 2: turn on the layout in this chart.**

```yaml
byServiceLayout:
  enabled: true
```

With Argo CD, step 1 is a change to the values of the `speedscale-operator` Application, and step 2 is a change to the values of this chart's Application. If you mirror images, mirror the Speedscale images of the new version first. To do step 1 in one sync, change the chart version and `otel_byoc_prefix` together; the new version restarts the operator.

If only one of the two is on, no traffic is lost and the old key shape is written:

| Forwarder `otel_byoc_prefix` | `byServiceLayout.enabled` | Object keys | Services in one object |
|---|---|---|---|
| on | on | `namespace=<namespace>/app=<service>/` layout | one |
| off, or an older Forwarder | on | `YYYY/MM/DD/logs_*` at the container root, with `.gz` added | several |
| on | off | `YYYY/MM/DD/logs_*` at the container root | several |
| off | off | `YYYY/MM/DD/logs_*` at the container root | several |

Set `otel_byoc_prefix` only on exporters that send to a bucket collector. On the Grafana exporter, a service name that exists in two namespaces gives two metric series with the same labels, so Prometheus shows wrong call rates and durations.

Before you enable it:

- **Check your reader.** Use proxymock `v2.5.1677` or later, which reads the `namespace=/app=` layout without a workload list.
- **New traffic can take up to 30 seconds to appear.** The collector holds each service's records in memory for up to `byServiceLayout.timeout` before it writes them. A collector crash can lose the records in that window.
- **Size the collector memory.** Set `resources.limits.memory` to at least 6 x records per second x average record size x `byServiceLayout.timeout` in seconds. For 1,000 records per second of 3.5 KB and 30 seconds that is 630 MB, so use `1Gi`. The default `512Mi` holds about 3 MB of records per second; above that it can drop traffic that fits with this option off. A shorter timeout needs less memory and makes more objects. When memory is short the collector refuses data: the Forwarder retries, its queue of 256 records fills, and it drops new records and counts them as `queue_full`.
- **Check the outage buffer.** `delivery.queueSize` counts objects, and this layout writes at least one object per active service every 30 seconds. With the default 1,000 the queue covers about 5 minutes of a storage outage for 100 services and 30 seconds for 1,000. Raise it for more services.

Object times are UTC and objects are gzip-compressed. A record with no namespace or service uses the name `undefined`. Characters other than letters, digits, `-`, `_`, `.` and `~` are URL-escaped in the key. Existing blobs are not moved: they stay at the container root, outside `byoc/`. The time in the blob name is when the Forwarder sent the first record in the blob, up to `byServiceLayout.timeout` before the write.

Blob names in this layout hold the time to the nanosecond and the number of records, for example `logs_15_04_05.123456789_250.json_42.gz`, so two batches do not overwrite each other. The date layout, which you get when either setting is off, keeps the exporter's name: the time to the second and a random number below 10,000. There, two blobs written in the same second can get the same name, and the later one silently replaces the earlier one.

Keep the pinned collector image. The blob name template is made for OpenTelemetry Collector Contrib `0.160.0`.

| Key | Default | Description |
|---|---|---|
| `byServiceLayout.enabled` | `false` | Write one service per object under `namespace=<namespace>/app=<service>/` |
| `byServiceLayout.timeout` | `30s` | Longest time the collector holds a service's records before it writes them. At most 60 seconds (`60s`, `1m` or `60000ms`): proxymock allows 1 minute between the time of a record and the time in its object key, so a longer value would hide records at the edge of a time range. |
| `byServiceLayout.sendBatchSize` | `1000` | Records of one service that trigger a write before the timeout. A higher value makes fewer objects and uses more collector memory. |
| `byServiceLayout.metadataCardinalityLimit` | `10000` | Most namespace and service pairs the collector accepts until it restarts. It rejects records of further services. |

## Configuration reference

| Key | Default | Description |
|---|---|---|
| `azure.url` | `https://CHANGEME.blob.core.windows.net/` | Storage account blob URL. `connection_string` overrides this, but it must be set. |
| `azure.container` | `byoc` | Blob container to write RRPairs into (must exist before installing) |
| `azure.connectionStringSecret` | `byoc-azureblob` | Name of the K8s Secret with the `connectionString` key |
| `image.otelCollector` | `otel/opentelemetry-collector-contrib:0.160.0@sha256:799dc6cf12c96192af37b5bdba804da8c10b3bc563b43cb90c3f3c58d9572ad6` | Pinned OTel Collector Contrib image containing the `azure_blob` exporter |
