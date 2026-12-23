# Speedscale BYOC — OTel Collector to Amazon S3 data-lake

Speedscale captures inbound + outbound traffic in the cluster and ships
RRPair logs through an OpenTelemetry Collector to an **Amazon S3** bucket
as partitioned OTLP JSON objects.

> **Legacy name:** this chart still lives at `charts/fluentbit-s3` for
> compatibility with existing GitOps references. It does not deploy Fluent Bit.

Use this scenario when you want a durable object-storage archive on AWS —
for compliance retention, Athena/Glue queries, downstream ML pipelines,
or proxymock replay — without a live query backend.

> **GCS instead of S3?** Use the native [`gcs` chart](../gcs/). The `fluentbit-gcs` chart is deprecated.

## Architecture

```mermaid
flowchart LR
  subgraph Yours[Your infrastructure]
    subgraph K8s[Kubernetes cluster<br/>GKE, EKS, AKS, or self-managed]
      Apps[Application pods]
      Cap[eBPF nettap / sidecar capture]
      Fwd[Speedscale Forwarder<br/>DLP + filter rules]
      OTel[OTel Collector<br/>OTLP gRPC :4317]
    end
    S3[(S3 bucket<br/>your AWS account<br/>OTLP JSON objects)]
  end
  SC[Speedscale Cloud<br/>app.speedscale.com]

  Apps --> Cap --> Fwd
  Fwd -->|OTLP gRPC| OTel
  OTel -->|PutObject| S3
  Fwd -.->|control plane only:<br/>registration, DLP config| SC
```

RRPairs never leave your infrastructure — the capture path terminates in your own S3 bucket. The dashed link is control plane only: the Operator registers the cluster and the Forwarder fetches its DLP config at startup. No RRPair data crosses it.

## Prerequisites

### 1. S3 bucket

```bash
aws s3api create-bucket \
  --bucket my-rrpair-archive \
  --region us-east-1
# For regions other than us-east-1, add:
# --create-bucket-configuration LocationConstraint=<region>

# Recommended: block public access
aws s3api put-public-access-block \
  --bucket my-rrpair-archive \
  --public-access-block-configuration "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"
```

### 2. IAM permissions

The OTel Collector pod needs `s3:PutObject` on the bucket. Use one of:

**Option A — Static credentials (any cluster)**

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject",
               "s3:CreateMultipartUpload", "s3:UploadPart",
               "s3:CompleteMultipartUpload", "s3:AbortMultipartUpload",
               "s3:ListBucket"],
    "Resource": ["arn:aws:s3:::my-rrpair-archive",
                 "arn:aws:s3:::my-rrpair-archive/*"]
  }]
}
```

Create an IAM user, attach the policy, generate an access key, then create the Secret:

```bash
kubectl create namespace byoc-s3
kubectl -n byoc-s3 create secret generic byoc-s3 \
  --from-literal=accessKeyId=AKIA... \
  --from-literal=secretAccessKey=...
```

**Option B — IRSA (EKS only, recommended)**

```bash
# Create IAM role with the policy above and a trust policy for your OIDC provider.
# Then set irsa.enabled=true and irsa.roleArn=arn:aws:iam::<account>:role/<role>
# No Secret needed — the pod picks up the role via projected token.
```

See [Amazon EKS IRSA documentation](https://docs.aws.amazon.com/eks/latest/userguide/iam-roles-for-service-accounts.html) for the full setup.

## Install

**Option A — Static credentials:**

```bash
helm repo add speedscale https://speedscale.github.io/operator-helm/
helm repo add speedscale-byoc https://speedscale.github.io/speedscale-byoc/
helm repo update

# Speedscale Operator + Forwarder
helm upgrade --install speedscale-operator speedscale/speedscale-operator \
  -n speedscale --create-namespace \
  --set apiKeySecret=speedscale-apikey \
  --set clusterName=<YOUR_CLUSTER_NAME> \
  --set 'forwarder.exporters.byoc_s3.otel_endpoint=http://otel-collector.byoc-s3.svc.cluster.local:4317' \
  --set 'forwarder.exporters.byoc_s3.filter_rule=standard' \
  --set 'forwarder.exporters.byoc_s3.dlp_config_id=standard'

# OTel Collector to S3 (static creds)
helm upgrade --install byoc-s3 speedscale-byoc/fluentbit-s3 \
  -n byoc-s3 --create-namespace \
  --set s3.bucket=my-rrpair-archive \
  --set s3.region=us-east-1 \
  --set s3.credentialsSecret=byoc-s3
```

To make proxymock imports fast in buckets that contain multiple workloads, add
known workload partitions:

```yaml
layout:
  enabled: true
  workloads:
    - namespace: banking-app
      appLabel: banking-gateway
    - namespace: banking-app
      appLabel: banking-transactions
```

When enabled, the chart writes matching records under
`byoc/namespace=<namespace>/app=<appLabel>/year=YYYY/month=MM/day=DD/hour=HH/minute=MM/`
and publishes `_speedscale/byoc-layout.json` so proxymock web can auto-detect
the layout. Records that do not match a configured workload still go to the
base `byoc/` prefix.

**Option B — IRSA:**

```bash
helm upgrade --install byoc-s3 speedscale-byoc/fluentbit-s3 \
  -n byoc-s3 --create-namespace \
  --set s3.bucket=my-rrpair-archive \
  --set s3.region=us-east-1 \
  --set s3.credentialsSecret="" \
  --set irsa.enabled=true \
  --set irsa.roleArn=arn:aws:iam::<ACCOUNT_ID>:role/<ROLE_NAME> \
  --set irsa.serviceAccountName=byoc-s3
```

## Verify

**1. Forwarder is wired**

```bash
kubectl -n speedscale get cm speedscale-forwarder \
  -o jsonpath='{.data.EXPORTERS}' | jq .
```

Expected: `byoc_s3` with `otel_endpoint` pointing at `byoc-s3`.

**2. OTel Collector is receiving logs**

```bash
kubectl -n byoc-s3 logs deploy/otel-collector --tail=50 | grep -E 'log_records|otelcol'
```

Non-zero `log_records` = Forwarder is delivering.

**3. OTel Collector is uploading to S3**

```bash
kubectl -n byoc-s3 logs deploy/otel-collector --tail=50 | grep -E 'awss3|exporter|error'
```

If you see `AccessDenied`, check IAM permissions and credentials.

**4. Objects appear in S3**

```bash
aws s3 ls s3://my-rrpair-archive --recursive | tail -10
```

Default layout: `byoc/year=YYYY/month=MM/day=DD/hour=HH/minute=MM/logs_<timestamp>_<uuid>.json`. Objects appear within ~30s of traffic flowing.

**5. Peek at a record**

```bash
aws s3 cp "$(aws s3 ls s3://my-rrpair-archive --recursive | tail -1 | awk '{print "s3://my-rrpair-archive/"$4}')" - \
  | jq 'keys'
```

## Troubleshoot

**`EXPORTERS` is null or missing `byoc_s3`**

Values weren't applied. Pass `forwarder.exporters.byoc_s3.*` on `helm upgrade`, then restart the operator: `kubectl -n speedscale rollout restart deploy/speedscale-operator`. The operator gives the Forwarder its exporters only when the operator starts, so a Forwarder restart alone changes nothing.

**OTel Collector not receiving records**

- Port must be **4317** (gRPC). Using `4318` is wrong for the Forwarder's gRPC dial.
- Namespace in the endpoint must match the release namespace.

**`http://` prefix required on `otel_endpoint`**

Always use `http://otel-collector.<namespace>.svc.cluster.local:4317`.

**OTel Collector: `NoCredentialProviders` / `AccessDenied`**

- Static creds: verify Secret name matches `s3.credentialsSecret`, keys are `accessKeyId` and `secretAccessKey`, and the IAM user has `s3:PutObject` on the bucket.
- IRSA: confirm the trust policy on the IAM role references your cluster's OIDC provider and the configured service account. Check the projected token is mounted: `kubectl -n byoc-s3 exec deploy/otel-collector -- env | grep AWS_WEB_IDENTITY`.

**Objects are too small or too numerous**

The current chart does not expose byte-size flush controls. The Collector path prioritizes OTLP correctness over Fluent Bit's S3 chunk controls.

**`proxymock import s3` returns zero RRPairs**

- Confirm objects exist with `aws s3 ls`
- Widen `--from` (e.g. `now-2h`)
- Check `--prefix`: `byoc/` for the current OTel layout, omit it for the legacy Fluent Bit layout with objects at the bucket root
- Check `--service` matches the service field exactly (case-sensitive)

## Upgrade

Give the upgrade the values that you set at install. Helm keeps them with the release:

```bash
helm repo update speedscale-byoc
helm get values byoc-s3 -n byoc-s3 -o yaml > values.yaml
helm upgrade byoc-s3 speedscale-byoc/fluentbit-s3 -n byoc-s3 -f values.yaml
```

Do not use `--reuse-values`. It keeps every value of the installed chart version, so the release keeps old defaults such as the collector image, and values that later chart versions added are missing. An upgrade from chart version `2.1.0` or earlier then fails the schema check.

Objects already in S3 are unaffected. Check the [CHANGELOG](CHANGELOG.md) for breaking changes.

## Data shape

Objects use the OTel `otlp_json` marshaler and Hive-style time partitions.

## Replay from the archive

```bash
proxymock import s3 \
  --bucket   my-rrpair-archive \
  --prefix   byoc/ \
  --region   us-east-1 \
  --service  java-server \
  --status   200 \
  --from     now-1h \
  --out      /tmp/snapshot

proxymock mock --in /tmp/snapshot
```

Credentials come from the standard AWS environment chain, so an `AWS_PROFILE` or exported key pair both work.

`--status` is an exact match here. For ranges, regexes, or anything else, use `--filter` with the Speedscale traffic filter language, for example `--filter '(service IS "java-server") AND (status IS "500")'`. Other filters: `--namespace`, `--endpoint`, `--direction`, `--trace-id`. Add `--follow` to keep importing as new objects land, and `--local-dir` to read a directory tree with the same layout instead of a bucket.

## One service per object

By default an object holds records of several services, so a reader must download objects to learn which services had traffic. Two settings together write one service per object and name the service in the object key:

```text
<s3.prefix>/namespace=<namespace>/app=<service>/year=YYYY/month=MM/day=DD/hour=HH/minute=mm/logs_*.json.gz
```

A bucket listing then shows every namespace and service, and when each had traffic, with no downloads.

**Step 1: turn on one export per service in the Forwarder.** Set `otel_byoc_prefix` on this collector's exporter, in the values of the `speedscale-operator` chart. It needs Forwarder `v2.5.1677` or later.

```yaml
forwarder:
  exporters:
    byoc_s3:
      otel_endpoint: http://otel-collector.byoc-s3.svc.cluster.local:4317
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
kubectl -n speedscale get cm speedscale-forwarder -o jsonpath='{.data.EXPORTERS}' | jq .byoc_s3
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
| off, or an older Forwarder | on | `<s3.prefix>/year=YYYY/...`, with `.gz` added | several |
| on | off | `<s3.prefix>/year=YYYY/...` | several |
| off | off | `<s3.prefix>/year=YYYY/...` | several |

Set `otel_byoc_prefix` only on exporters that send to a bucket collector. On the Grafana exporter, a service name that exists in two namespaces gives two metric series with the same labels, so Prometheus shows wrong call rates and durations.

Before you enable it:

- **Check your reader.** Use proxymock `v2.5.1677` or later, which reads the `namespace=/app=` layout without a workload list.
- **New traffic can take up to 30 seconds to appear.** The collector holds each service's records in memory for up to `byServiceLayout.timeout` before it writes them. A collector crash can lose the records in that window.
- **Size the collector memory.** Set `resources.limits.memory` to at least 6 x records per second x average record size x `byServiceLayout.timeout` in seconds. For 1,000 records per second of 3.5 KB and 30 seconds that is 630 MB, so use `1Gi`. The default `512Mi` holds about 3 MB of records per second; above that it can drop traffic that fits with this option off. A shorter timeout needs less memory and makes more objects. When memory is short the collector refuses data: the Forwarder retries, its queue of 256 records fills, and it drops new records and counts them as `queue_full`.
- **The old layout manifest can stay.** If you used `layout.enabled` before, the bucket still has `_speedscale/byoc-layout.json`. proxymock `v2.5.1677` or later reads only the base prefix from it and lists every service in the bucket.
- **Update Athena and Glue.** Keys move under `namespace=`, so tables and partitions located at `byoc/year=...` get no new data.
- **Check the outage buffer.** `delivery.queueSize` counts objects, and this layout writes at least one object per active service every 30 seconds. With the default 1,000 the queue covers about 5 minutes of a storage outage for 100 services and 30 seconds for 1,000. Raise it for more services.

Object times are UTC and objects are gzip-compressed. A record with no namespace or service uses the name `undefined`. Characters other than letters, digits, `-`, `_`, `.` and `~` are URL-escaped in the key. Existing objects are not moved. This option needs no workload list and cannot be combined with `layout.enabled`.

| Key | Default | Description |
|---|---|---|
| `byServiceLayout.enabled` | `false` | Write one service per object under `namespace=<namespace>/app=<service>/` |
| `byServiceLayout.timeout` | `30s` | Longest time the collector holds a service's records before it writes them. At most 60 seconds (`60s`, `1m` or `60000ms`): proxymock allows 1 minute between the time of a record and the time in its object key, so a longer value would hide records at the edge of a time range. |
| `byServiceLayout.sendBatchSize` | `1000` | Records of one service that trigger a write before the timeout. A higher value makes fewer objects and uses more collector memory. |
| `byServiceLayout.metadataCardinalityLimit` | `10000` | Most namespace and service pairs the collector accepts until it restarts. It rejects records of further services. |

## Athena / Glue integration

By default, objects are written under Hive-style time partitions:
`byoc/year=YYYY/month=MM/day=DD/hour=HH/minute=MM/`.

With `layout.enabled=true`, configured workloads are additionally partitioned
by namespace and app label:
`byoc/namespace=<namespace>/app=<appLabel>/year=YYYY/month=MM/day=DD/hour=HH/minute=MM/`.

The object body uses OTel JSON, not the old flattened RRPair NDJSON shape. Build
Athena tables from the actual OTel JSON structure you want to query.

## Configuration reference

| Key | Default | Description |
|---|---|---|
| `s3.bucket` | `my-rrpair-archive` | S3 bucket name |
| `s3.region` | `us-east-1` | AWS region where the bucket lives |
| `s3.prefix` | `byoc` | Base S3 prefix for archived OTLP JSON objects |
| `s3.credentialsSecret` | `byoc-s3` | K8s Secret with `accessKeyId` + `secretAccessKey`. Set to `""` for IRSA. |
| `irsa.enabled` | `false` | Enable IRSA (EKS only) — creates an annotated ServiceAccount |
| `irsa.roleArn` | `""` | IAM role ARN for IRSA. Required when `irsa.enabled=true`. |
| `irsa.serviceAccountName` | `byoc-s3` | Name of the ServiceAccount created when IRSA is enabled. |
| `layout.enabled` | `false` | Enable workload-aware prefixes and publish `_speedscale/byoc-layout.json` |
| `layout.workloads` | `[]` | Known workloads to partition by `namespace` and `appLabel` |
| `image.otelCollector` | `otel/opentelemetry-collector-contrib:0.108.0` | OTel Collector image |
| `image.awsCli` | `amazon/aws-cli:2.17.52` | AWS CLI image used by the optional layout manifest upload job |
