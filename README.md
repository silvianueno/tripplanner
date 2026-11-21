# Group Trip Planner ✈️

ESADE Cloud Solutions project — Alejandra Ruiz, Anna Espelt, Silvia Nueno, Martina Ollé, Adriana Martinez.

A serverless web app on AWS: one traveller creates a trip and shares a link, every member answers a short
questionnaire, swipes place cards and writes free text, and the app generates a day-by-day itinerary that
balances the whole group **and explains the compromises it made**.

## Architecture

```mermaid
flowchart LR
  U[Browsers / phones] -->|HTTPS| CF[CloudFront CDN]
  CF -->|OAC| S3F[(S3 frontend - private)]
  U -->|sign up / sign in| COG[Amazon Cognito<br/>user pool]
  U -->|HTTPS + Cognito JWT| GW[API Gateway HTTP API<br/>JWT authorizer · CORS · throttling]
  GW --> API[Lambda api]
  API --> DDB[(DynamoDB<br/>trips · members · itineraries)]
  API -->|async invoke| ETL[Lambda places-fetcher<br/>ETL]
  API -->|async invoke| GEN[Lambda generator]
  API -->|free text| BR[Amazon Bedrock<br/>Nova Lite]
  ETL --> SM[Secrets Manager]
  ETL --> OTM[OpenTripMap API<br/>or seed data]
  ETL --> PL[(DynamoDB places<br/>cache with TTL)]
  ETL --> DL[(S3 data lake<br/>raw/ · curated/)]
  GEN --> PL
  GEN --> DDB
  GEN -->|grounded texts| BR
  GEN --> DLA[(S3 analytics/)]
  API -->|subscribe e-mail| SNS[Amazon SNS<br/>trip-ready topic]
  GEN -->|trip complete| SNS
  SNS -->|e-mail itinerary| U
  DL --> ATH[Glue Data Catalog + Athena]
  DLA --> ATH
```

| Layer | Service | Why |
|---|---|---|
| Frontend | S3 + CloudFront (OAC) | static HTML/JS, HTTPS, private bucket |
| Identity | Amazon Cognito user pool (email + password) | real user accounts; API Gateway verifies the JWT on every route |
| API | API Gateway HTTP API → Lambda `api` | serverless REST backend, Cognito JWT authorizer, CORS, throttling |
| Async work | Lambda async invoke (`places-fetcher`, `generator`) | LLM calls exceed API Gateway's ~30 s limit; the frontend polls |
| Data | DynamoDB (4 tables, on-demand) | key-value access, TTL cache for places |
| AI | Amazon Bedrock (Converse API, `amazon.nova-lite-v1:0`) | free text → JSON, itinerary texts and trade-offs |
| Notifications | Amazon SNS topic, e-mail subscriptions with a filter policy | when all travellers have answered, the itinerary is e-mailed to the group (pub/sub + message filtering) |
| Data lake | S3 raw / curated / analytics + Glue Catalog + Athena | ETL zones, SQL analytics on itineraries |
| Security | IAM least privilege (or LabRole), Secrets Manager, HTTPS | see `infra/iam.tf` |
| Ops | CloudWatch Logs + alarms, GitHub Actions, Terraform | IaC + GitOps |

## Repository layout (one owner per folder)

| Folder | Owner | Content |
|---|---|---|
| `infra/` | Alejandra | Terraform for everything above |
| `backend/` | Anna | `api.py` (6 endpoints), `worker.py` (generation pipeline), `db.py`, `validation.py`, `notify.py` (SNS e-mails) |
| `places/` | Silvia | ETL (`fetcher.py`, `opentripmap.py`, `transform.py`, `storage.py`), `scheduler.py`, `seed/` |
| `scoring/` | Martina | `score.py`: per-member scores, fair group selection, conflicts |
| `llm/` | Adriana | `bedrock.py`, `prompts.py`, `free_text.py` (`parse_free_text`), `itinerary.py` |
| `frontend/` | Adriana | `index.html`, `app.js`, `styles.css` |
| `.github/workflows/` | Alejandra | CI (tests, fmt/validate, Trivy, plan + PR comment), release (apply), destroy |

## Run it locally (no AWS needed)

```bash
pip install -r requirements-dev.txt
pytest                                  # 64 tests, AWS mocked with moto
python scripts/local_server.py          # http://localhost:8000 (sign-up codes and trip e-mails are printed in this terminal)
```

The local server simulates DynamoDB and S3 in memory, uses the seed places and rule-based texts (no LLM).
Open a second browser or a private window to join as another traveller.

## Deploy to AWS Academy

1. **Start the lab** and copy *AWS Details → AWS CLI* into a file called `credentials` (git-ignored).
   `export AWS_SHARED_CREDENTIALS_FILE=$(pwd)/credentials`
2. **Check what the account allows** (decides two settings in `infra/terraform.tfvars`):
   - Can you create IAM roles? (command in `terraform.tfvars`). Yes → `create_iam_roles = true`.
   - Does Bedrock answer? `aws bedrock-runtime converse --model-id amazon.nova-lite-v1:0 --messages '[{"role":"user","content":[{"text":"hi"}]}]' --region us-east-1`.
     No → `llm_mode = "mock"`.
3. **State bucket**: `./scripts/bootstrap_backend.sh` (creates the S3 bucket and `infra/backend.conf`).
4. **First deploy from your laptop** (Terraform ≥ 1.10):
   ```bash
   cd infra
   terraform fmt -recursive        # commit any formatting change
   terraform init -backend-config=backend.conf
   terraform plan
   terraform apply
   terraform output frontend_url
   ```
   Commit the generated `.terraform.lock.hcl`.
5. **GitOps from then on**: create the GitHub repo, then
   ```bash
   gh variable set s3_bucket --body "<state bucket>"
   ./scripts/set_github_secrets.sh credentials     # repeat after every lab restart (tokens expire)
   gh secret set OPENTRIPMAP_API_KEY --body "<key>"   # optional
   ```
   Branch → PR (CI posts the plan as a comment) → merge → publish a release `v0.x.y` → `release.yml` applies.
6. **Save credit**: Actions → *Destroy* → type `destroy`.

## Contract notes (to confirm in the group chat)

- Region is **us-east-1**: AWS Academy only allows us-east-1/us-west-2 (the contract said eu-west-1/eu-central-1).
- Backward-compatible extensions: scoring returns `selectedPlaceIds` and `memberSatisfaction`; the itinerary adds
  `summary`, `memberSatisfaction` and `distanceKm` per day; `POST /trips` also needs `creatorName` and returns the
  creator's `memberId`; `GET /trips/{id}` adds `placeDetails` so the frontend can show names.
- **Cognito (required by the professor)**: every call sends `Authorization: Bearer <Cognito ID token>` instead of
  `X-Member-Id`. API Gateway rejects missing or invalid tokens with 401; the member id of a trip is the user's
  Cognito `sub`. Joining still needs the invite token; joining twice with the same account is a no-op (200).
  `POST /trips/{id}/join` therefore no longer creates a random member id.
- **Trip size + e-mail (SNS)**: `POST /trips` also needs `groupSize` (2–10 travellers, creator included).
  `POST /trips/{id}/join` answers 409 when the trip is full. When the last of the `groupSize` travellers saves
  their preferences, the generation starts by itself (the creator can still generate earlier by hand) and the
  worker e-mails the itinerary once to every traveller. `GET /trips/{id}` adds `groupSize` and `emailSent`.
  Trips created before this change (no `groupSize`) keep the old behaviour.
- **My trips (`GET /trips`)**: new route returning every trip of the signed-in user (destination, dates, status,
  role), newest first, like Tricount's list of groups: it works on any device because it comes from DynamoDB, not
  from the browser. It queries a new GSI `byMember` on the members table (PK `memberId` = Cognito `sub`, SK
  `joinedAt`, projecting only `name`, `isCreator`, `submitted`) and reads the trips with one `BatchGetItem`.
  The list never includes invite tokens. Adding the GSI is an in-place update: existing rows are indexed automatically.
- **Traveller profiles**: `POST /trips/{id}/preferences` now returns `profile` (`{id, name, emoji}` or null) and
  `GET /trips/{id}` adds `members[].profile`. Assigned once by a K-Means model on a SageMaker Serverless endpoint
  and stored in the members table (`profileJson`). Optional: `enable_traveller_profiles`. See `PERFILES_SAGEMAKER.md`.

## Known limitations

- Places come from OpenTripMap (approximate ratings, no prices) or from a curated seed for Barcelona, Rome and London.
- Scheduling is greedy by proximity, not real route optimisation; far places (e.g. Ostia beach) can end up in a city day.
- Anyone **signed in** with the invite link can join a trip (the link is the invitation; Cognito proves who joined).
- Cognito sends emails with its built-in sender (about 50 per day): enough for the MVP, SES would be needed in production.
- SNS e-mail subscriptions must be confirmed: each traveller receives an "AWS Notification - Subscription Confirmation"
  e-mail the first time they create or join a trip, and only confirmed addresses get the itinerary. The e-mail is
  plain text (SNS), sent once per trip; SES would allow HTML e-mails in production.
- If the organiser generates before everyone has answered, that itinerary is a preview: the remaining travellers
  can still answer, and the e-mail goes out (with a new itinerary) when the last one does.
- LLM output varies between runs; structure never comes from the LLM, only texts.
