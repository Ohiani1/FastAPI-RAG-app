# Deploying to AWS

The API runs as a Docker container on one EC2 instance, pulling its image from ECR. The
static frontend is in S3. One CloudFront distribution serves both over HTTPS:

```
Browser ──HTTPS──> CloudFront ──/api/*──> EC2 (Elastic IP, port 80, CloudFront-only)
                       │                    └─ Docker: askdocs-api  ──> Supabase Postgres
                       └──everything else──> S3 (private, read through Origin Access Control)

GitHub Actions ──OIDC──> DeployRole ──> push image to ECR, restart container via SSM,
                                        upload site to S3, invalidate CloudFront
```

Everything is defined in `infra/aws.yaml` (CloudFormation). Secrets are SecureStrings in
SSM Parameter Store under `/askdocs/`, read by the instance when the container starts.
There is no SSH: the instance's security group only accepts CloudFront, and you get a shell
through Session Manager.

## What it costs

Roughly **$13 a month** if left running in us-east-2, before any free-tier credits:
about $7.60 for the t3.micro instance, $3.65 for the Elastic IP (AWS charges for every
public IPv4 address), $1.30 for the 16 GB disk, and cents for S3, ECR, CloudFront and logs
at demo traffic. Check the AWS Pricing Calculator for current prices, and set a budget alert
(Billing → Budgets) before you start. Stopping the instance cuts the instance cost, but the
Elastic IP is still billed.

## One-time setup

You need the AWS CLI v2, signed in to your account (`aws sts get-caller-identity` should
work), and admin-level access to create the stack. Commands use `us-east-2`, next to the
Supabase database; change it everywhere if your database is elsewhere.

### 1. Pin the docs version (for CI)

```bash
git -C data/fastapi rev-parse HEAD > .docs-commit
git add .docs-commit
```
CI's eval checks out exactly this commit, so results don't shift when the FastAPI docs change.

### 2. Look up CloudFront's prefix list

```bash
aws ec2 describe-managed-prefix-lists --region us-east-2 \
  --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing \
  --query 'PrefixLists[0].PrefixListId' --output text
```
Note the `pl-...` value. The instance will only accept traffic from these CloudFront ranges.

### 3. Create the stack

```bash
aws cloudformation deploy --region us-east-2 \
  --stack-name askdocs \
  --template-file infra/aws.yaml \
  --capabilities CAPABILITY_IAM \
  --parameter-overrides \
      GitHubRepo=<your-github-user>/FastAPI-RAG-app \
      GitHubOwnerId=<owner-id> \
      GitHubRepoId=<repo-id> \
      CloudFrontPrefixListId=pl-xxxxxxxx
```
GitHub may sign its deploy tokens with your account's and repo's numeric IDs
(`repo:owner@123/repo@456:ref:refs/heads/main`) instead of just their names, so the
role accepts both forms. Get the two IDs with
`gh api repos/<owner>/FastAPI-RAG-app --jq '.owner.id, .id'`, or open
`https://api.github.com/repos/<owner>/FastAPI-RAG-app` and read `owner.id` and `id`.
This takes 5–10 minutes (most of it is CloudFront). If the stack fails with "Provider with
url https://token.actions.githubusercontent.com already exists", your account already has
GitHub's OIDC provider: add `CreateGitHubOidcProvider=false` and run it again.

### 4. Store the API's secrets

```bash
python scripts/aws_put_secrets.py --region us-east-2 --dry-run   # check first
python scripts/aws_put_secrets.py --region us-east-2
```
It copies `DATABASE_URL`, the API keys and the settings from your `.env` into
`/askdocs/...`. If `.env` has no `ADMIN_TOKEN`, it generates one and prints it once: save it
for the admin page.

### 5. Connect GitHub

Print the stack outputs:
```bash
aws cloudformation describe-stacks --region us-east-2 --stack-name askdocs \
  --query 'Stacks[0].Outputs' --output table
```
In GitHub, go to **Settings → Secrets and variables → Actions**.

**Variables** (Variables tab), copied from the outputs:

| Variable | Stack output |
|---|---|
| `AWS_REGION` | AwsRegion |
| `AWS_ROLE_ARN` | DeployRoleArn |
| `ECR_REPOSITORY_URI` | EcrRepositoryUri |
| `EC2_INSTANCE_ID` | InstanceId |
| `WEB_BUCKET` | WebBucket |
| `CLOUDFRONT_DISTRIBUTION_ID` | DistributionId |
| `SITE_URL` | SiteUrl |

**Secrets** (Secrets tab), used by the eval workflows: `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, and optionally `COHERE_API_KEY`.

With the GitHub CLI instead: `gh variable set AWS_REGION --body us-east-2`, and so on.

### 6. First deploy

Push to `main`. CI runs; when it passes, the **Deploy** workflow builds and pushes the
image, restarts the container, uploads the site, and checks the live URL. (Or run Deploy by
hand: Actions → Deploy → Run workflow.)

Then open the `SiteUrl` output and ask a question. The admin dashboard is at
`<SiteUrl>/admin/`.

### 7. Check that answers really stream through CloudFront

```bash
curl -N -X POST "$SITE_URL/api/ask/stream" -H 'content-type: application/json' \
  -d '{"question":"How do I stream Server-Sent Events?"}'
```
Events should print a few at a time as they arrive, not all at once at the end.

## Day to day

| Task | How |
|---|---|
| See API logs | `aws logs tail /askdocs/api --follow --region us-east-2` |
| Shell on the instance | `aws ssm start-session --target <InstanceId> --region us-east-2` (needs the Session Manager plugin) |
| Change a secret or setting | edit `.env`, rerun `aws_put_secrets.py`, then rerun the Deploy workflow (or run `sudo /usr/local/bin/askdocs-deploy` in a session) |
| Roll back | revert the commit on `main`; CI and Deploy ship the previous version |
| Reload the docs | run `python -m ingest.load` locally with `DATABASE_URL` pointing at Supabase |

A deploy restarts the container, so the API is unavailable for a few seconds. For a demo
that's acceptable; zero-downtime deploys would need a second instance behind a load
balancer (or ECS).

## Tearing it down

```bash
aws s3 rm "s3://<WebBucket>" --recursive --region us-east-2
aws ecr delete-repository --repository-name askdocs-api --force --region us-east-2
aws cloudformation delete-stack --stack-name askdocs --region us-east-2
```
The bucket and the ECR repository must be empty before CloudFormation can delete them.
SSM parameters aren't part of the stack; remove them with:
```bash
for name in $(aws ssm get-parameters-by-path --path /askdocs/ --region us-east-2 \
                --query 'Parameters[].Name' --output text); do
  aws ssm delete-parameter --name "$name" --region us-east-2
done
```

## Why this design

- **EC2 + Docker instead of ECS or App Runner:** App Runner stopped taking new customers in
  2026, and ECS Express Mode adds an Application Load Balancer that costs more than the
  instance itself. One instance running the same image as CI is cheap and easy to reason about.
- **CloudFront in front of EC2:** HTTPS without a load balancer or a domain name, and the
  site and API share one origin, so there's no CORS to configure.
- **No SSH, no AWS keys in GitHub:** Session Manager and Run Command replace SSH; GitHub
  Actions gets short-lived credentials through OIDC, limited to this repo's `main` branch.
- **Secrets in SSM Parameter Store:** encrypted, free at this scale, and never baked into the
  image.