# GitHub-to-AWS CI/CD Setup Guide

This document describes the GitHub Actions CI/CD pipeline defined in `.github/workflows/docker-build.yml` and the manual AWS IAM, Amazon ECR, and EC2/SSM configuration steps required before enabling automated deployment.

## 1. Pipeline Overview and Safety Gate

The workflow defines three sequential jobs:

1. `ci-verify` (runs on `pull_request` to `main`, `push` to `main`, and `workflow_dispatch`):
   - Executes `mvn -f backend-java/pom.xml -B test` on JDK 21 (Temurin).
   - Installs lightweight CPU test dependencies and runs `pytest backend-ai/tests/ -v` on Python 3.11.
   - Runs `npm --prefix frontend ci`, `npm --prefix frontend run lint`, and `npm --prefix frontend run build` on Node.js 22.
   - Validates `docker compose -f docker-compose.yml config --quiet` and `docker compose -f docker-compose.yml -f docker-compose.build.yml config --quiet` using non-production dummy variables.
   - Scans tracked repository files for private key headers and AWS access key patterns.
2. `build-and-push-ecr` (`needs: ci-verify`, runs on `push` to `main` and `workflow_dispatch`):
   - Authenticates to AWS using `aws-actions/configure-aws-credentials@v4` and logs into Amazon ECR.
   - Builds and pushes `visual-search/backend-ai`, `visual-search/backend-java`, and `visual-search/frontend` with Docker Buildx (`type=gha` layer caching), tagging each image with `${{ github.sha }}` and `latest`.
3. `deploy-aws-ec2` (`needs: build-and-push-ecr`, gated by `if: vars.AWS_DEPLOY_ENABLED == 'true'`):
   - Disabled by default so stopped EC2 instances are never mutated automatically during pushes or pull requests.
   - When `AWS_DEPLOY_ENABLED` is explicitly set to `true`, deploys to EC2 via AWS Systems Manager (`aws ssm send-command` when `AWS_EC2_INSTANCE_ID` is configured) or via SSH fallback (`EC2_HOST`, `EC2_USER`, `EC2_SSH_KEY`), pulls the new `${{ github.sha }}` images, runs `docker compose up -d --remove-orphans`, and verifies `/health`.

## 2. Required GitHub Variables and Secrets

Configure the following entries in the GitHub repository under `Settings` -> `Secrets and variables` -> `Actions`.

### 2.1 Repository Variables (`Variables` tab)

| Name | Required | Example Value | Description |
| :--- | :--- | :--- | :--- |
| `AWS_REGION` | Recommended | `ap-southeast-1` | Target AWS region for Amazon ECR and SSM (defaults to `ap-southeast-1` if omitted). |
| `ECR_REGISTRY` | Recommended | `123456789012.dkr.ecr.ap-southeast-1.amazonaws.com` | ECR registry URI; falls back to the login action output if omitted. |
| `AWS_DEPLOY_ENABLED` | Required for deploy | `false` | Safety gate for `deploy-aws-ec2`. Keep `false` (or unset) while EC2 is stopped; set to `true` only when ready to deploy. |
| `EC2_APP_DIR` | Optional | `/opt/visual-search` | Remote working directory on EC2 containing `docker-compose.yml` and `.env`. |

### 2.2 Repository Secrets (`Secrets` tab)

| Name | Required | Description |
| :--- | :--- | :--- |
| `AWS_ACCESS_KEY_ID` | Yes (for ECR/SSM) | IAM access key ID for the CI/CD deployment user. |
| `AWS_SECRET_ACCESS_KEY` | Yes (for ECR/SSM) | IAM secret access key for the CI/CD deployment user. |
| `AWS_REGION` | Optional | Fallback region if `vars.AWS_REGION` is not defined. |
| `AWS_EC2_INSTANCE_ID` | Yes (SSM mode) | Target EC2 instance ID (preferred deployment path; avoids opening SSH port 22). |
| `EC2_HOST` | Yes (SSH mode) | EC2 public IP or DNS name (used only if `AWS_EC2_INSTANCE_ID` is empty). |
| `EC2_USER` | Optional (SSH mode) | SSH username (defaults to `ubuntu` if omitted). |
| `EC2_SSH_KEY` | Yes (SSH mode) | Private SSH key in PEM format matching the EC2 authorized key. |

## 3. Manual AWS Infrastructure Setup Steps

### 3.1 Create Amazon ECR Repositories

Execute the following AWS CLI commands in the target region (`ap-southeast-1`):

```bash
aws ecr create-repository --repository-name visual-search/backend-ai --region ap-southeast-1
aws ecr create-repository --repository-name visual-search/backend-java --region ap-southeast-1
aws ecr create-repository --repository-name visual-search/frontend --region ap-southeast-1
```

Expected output includes `"repositoryUri"` for each repository, for example:

```json
{
    "repository": {
        "repositoryName": "visual-search/backend-ai",
        "repositoryUri": "123456789012.dkr.ecr.ap-southeast-1.amazonaws.com/visual-search/backend-ai"
    }
}
```

### 3.2 Create the CI/CD IAM Policy and User

Create a dedicated IAM user (for example, `github-actions-visual-search`) with programmatic access and attach a least-privilege policy granting ECR push and SSM command execution permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ECRAuth",
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Sid": "ECRPushRepositories",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:CompleteLayerUpload",
        "ecr:GetDownloadUrlForLayer",
        "ecr:InitiateLayerUpload",
        "ecr:PutImage",
        "ecr:UploadLayerPart",
        "ecr:BatchGetImage"
      ],
      "Resource": "arn:aws:ecr:ap-southeast-1:<ACCOUNT_ID>:repository/visual-search/*"
    },
    {
      "Sid": "SSMDeploy",
      "Effect": "Allow",
      "Action": [
        "ssm:SendCommand"
      ],
      "Resource": [
        "arn:aws:ec2:ap-southeast-1:<ACCOUNT_ID>:instance/<INSTANCE_ID>",
        "arn:aws:ssm:ap-southeast-1::document/AWS-RunShellScript"
      ]
    },
    {
      "Sid": "SSMCommandStatus",
      "Effect": "Allow",
      "Action": [
        "ssm:GetCommandInvocation",
        "ssm:ListCommandInvocations"
      ],
      "Resource": "*"
    }
  ]
}
```

### 3.3 Configure EC2 Instance Profile (SSM + ECR Pull)

1. Attach the AWS managed policies `AmazonEC2ContainerRegistryReadOnly` and `AmazonSSMManagedInstanceCore` to the IAM role associated with the EC2 instance profile.
2. Verify that `amazon-ssm-agent` and Docker Engine with the Compose v2 plugin (`docker compose version`) are running on the EC2 host.

### 3.4 Prepare the Runtime Directory on EC2

On the EC2 host, place `docker-compose.yml` and a production `.env` file in `/opt/visual-search` (or the directory specified by `EC2_APP_DIR`):

```bash
sudo mkdir -p /opt/visual-search
sudo chown "$USER:$USER" /opt/visual-search
cd /opt/visual-search
cp .env.example .env
```

Replace every `change-this-*` and `your-*` value in `/opt/visual-search/.env` with strong, unique secrets before starting the stack:

- `JWT_SECRET` (at least 32 UTF-8 bytes of random entropy)
- `POSTGRES_PASSWORD`
- `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`
- `RABBITMQ_USER`, `RABBITMQ_PASSWORD`, `RABBITMQ_URL`
- `REDIS_PASSWORD`
- `APP_ADMIN_USERNAME`, `APP_ADMIN_EMAIL`, `APP_ADMIN_PASSWORD`
- `MINIO_PUBLIC_URL` and `VITE_MINIO_PUBLIC_URL` matching the EC2 public host or domain

## 4. Verification and Troubleshooting

### 4.1 Verifying a Run

1. Open the repository `Actions` tab on GitHub and inspect the latest `CI/CD — Verify, Build ECR & Deploy AWS EC2` run.
2. Confirm `ci-verify` passes all four verification blocks (Java, Python, Frontend, Compose + Secret Scan).
3. On `main` pushes with AWS credentials configured, confirm `build-and-push-ecr` logs `Pushing ...` for all three images.
4. When `AWS_DEPLOY_ENABLED` is `false` or unset, confirm `deploy-aws-ec2` shows `Skipped`.

### 4.2 Common Failures and Root Causes

- **`Missing AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY secret`**: The `build-and-push-ecr` job ran on `main` push without repository AWS credentials. Add both secrets under `Settings` -> `Secrets and variables` -> `Actions`.
- **`ssm:SendCommand` fails with `InvalidInstanceId`**: The EC2 instance is stopped, `amazon-ssm-agent` is offline, or the instance profile lacks `AmazonSSMManagedInstanceCore`. Start the instance only when ready to deploy and confirm `Online` status in AWS Systems Manager -> `Fleet Manager`.
- **`Health verification timed out` on EC2**: One of the containers failed startup validation (commonly a placeholder secret in `.env` rejected by `SecurityConfigValidator`). Inspect `docker compose logs backend-java backend-ai` on the EC2 host and update `.env` with non-placeholder values.
