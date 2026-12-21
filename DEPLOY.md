# Deploying to Google Cloud Run

These commands have **not been run yet** (they need a GCP project and billing). If a flag is rejected, check
`gcloud <command> --help`; the intent of each step is stated so it can be adapted.

Replace the placeholders first:

```sh
PROJECT=your-project-id          # created in the console
REGION=asia-east1                # Taiwan; pick once, use everywhere
BUCKET=$PROJECT-zhuyin-results   # must be globally unique
SA=zhuyin-run
BILLING=XXXXXX-XXXXXX-XXXXXX     # gcloud billing accounts list
CONTACT=you@example.com          # shown on the public /legal page
gcloud config set project $PROJECT
```

## 0. Budget alert FIRST (before anything that costs money)

Budgets only **alert**; they do not stop spending. The real brakes are step 6's `--max-instances`, the daily limits,
and the page/file limits in the app.

```sh
gcloud services enable billingbudgets.googleapis.com
gcloud billing budgets create --billing-account=$BILLING --display-name=zhuyin-pdf \
  --budget-amount=10USD \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0
```

## 1. APIs

```sh
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  firestore.googleapis.com storage.googleapis.com secretmanager.googleapis.com cloudscheduler.googleapis.com
```

## 2. Private results bucket (24 h)

```sh
gcloud storage buckets create gs://$BUCKET --location=$REGION \
  --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0
echo '{"rule":[{"action":{"type":"Delete"},"condition":{"age":1}}]}' > /tmp/lifecycle.json
gcloud storage buckets update gs://$BUCKET --lifecycle-file=/tmp/lifecycle.json
```

`--soft-delete-duration=0` matters: soft delete would otherwise keep deleted results for 7 days.
Lifecycle works in whole days, so it is only a backstop; the app enforces 24 h itself (step 7).

## 3. Firestore (daily counters)

```sh
gcloud firestore databases create --location=$REGION --type=firestore-native
gcloud firestore fields ttls update expires_at --collection-group=ratelimits --enable-ttl
```

## 4. Service account with minimum rights

```sh
gcloud iam service-accounts create $SA
SA_EMAIL=$SA@$PROJECT.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA_EMAIL --role=roles/datastore.user
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA_EMAIL --role=roles/storage.objectUser
```

## 5. Secrets

```sh
openssl rand -hex 32 | gcloud secrets create zhuyin-ip-secret --data-file=-
openssl rand -hex 32 | gcloud secrets create zhuyin-purge-token --data-file=-
for s in zhuyin-ip-secret zhuyin-purge-token; do
  gcloud secrets add-iam-policy-binding $s --member=serviceAccount:$SA_EMAIL --role=roles/secretmanager.secretAccessor
done
```

## 6. Deploy

The app refuses to start in production unless the safety settings below are present.

```sh
gcloud run deploy zhuyin-pdf --source . --region $REGION --service-account $SA_EMAIL \
  --allow-unauthenticated --min-instances 0 --max-instances 2 \
  --memory 2Gi --cpu 2 --concurrency 4 --timeout 120 \
  --set-env-vars ZHUYIN_STORAGE_BACKEND=gcs,ZHUYIN_GCS_BUCKET=$BUCKET,ZHUYIN_LIMITER_BACKEND=firestore,ZHUYIN_CONCURRENCY=1,ZHUYIN_TRUST_PROXY=1,ZHUYIN_CONTACT_EMAIL=$CONTACT,ZHUYIN_DAILY_LIMIT_PER_IP=10,ZHUYIN_DAILY_LIMIT_GLOBAL=150 \
  --set-secrets ZHUYIN_IP_SECRET=zhuyin-ip-secret:latest,ZHUYIN_PURGE_TOKEN=zhuyin-purge-token:latest
```

All variables go in ONE `--set-env-vars` flag (gcloud keeps only the last of repeated flags).

The two daily limits (10 per IP, 150 per site) and `--max-instances 2` were chosen by the author as a conservative start; review the real bill after the first one or two months before loosening them.
`--allow-unauthenticated` is required because the site is public.

## 7. Hourly purge (scale-to-zero means the in-process loop may not be running)

```sh
URL=$(gcloud run services describe zhuyin-pdf --region $REGION --format='value(status.url)')
TOKEN=$(gcloud secrets versions access latest --secret=zhuyin-purge-token)
gcloud scheduler jobs create http zhuyin-purge --location=$REGION --schedule="0 * * * *" \
  --uri="$URL/internal/purge" --http-method=POST --headers="Authorization=Bearer $TOKEN"
```

## 8. Check on the live service

1. Open the URL, convert a small PDF, download it. Check the `results` bucket holds two objects, and that opening an
   object's public URL is denied.
2. **Client IP**: convert from two different networks (e.g. Wi-Fi and phone data) and confirm Firestore's
   `ratelimits` collection gets two different per-IP documents. The app takes the *last* `X-Forwarded-For` entry,
   which is correct when Cloud Run is reached directly; behind a Google load balancer it would be the second-to-last.
3. Exceed the per-IP limit once to see the "今天的免費次數用完了" message.
4. Cloud Logging: filter `jsonPayload.event="conversion"`; confirm no file names or IPs appear in our entries.
5. Measure the cold-start time and a 30-page picture book (CLAUDE.md asks for one measurement on Cloud Run).
6. Set Cloud Monitoring alerts (service errors, failure rate) and, if wanted, a custom domain.
