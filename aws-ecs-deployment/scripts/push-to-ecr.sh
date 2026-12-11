#!/usr/bin/env bash
#
# Build the Docker image and push it to AWS ECR.
#
# Usage:
#   AWS_ACCOUNT_ID=123456789012 AWS_REGION=us-east-1 ./scripts/push-to-ecr.sh [tag]
#
# Requires: AWS CLI (configured), Docker.
set -euo pipefail

# --- Config (override via environment) --------------------------------------
: "${AWS_ACCOUNT_ID:?Set AWS_ACCOUNT_ID}"
AWS_REGION="${AWS_REGION:-us-east-1}"
REPO_NAME="${REPO_NAME:-simple-openai-agent}"
IMAGE_TAG="${1:-latest}"

REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"
IMAGE_URI="${REGISTRY}/${REPO_NAME}:${IMAGE_TAG}"

echo ">> Target image: ${IMAGE_URI}"

# --- 1. Ensure the ECR repository exists ------------------------------------
echo ">> Ensuring ECR repository '${REPO_NAME}' exists..."
aws ecr describe-repositories --repository-names "${REPO_NAME}" --region "${AWS_REGION}" >/dev/null 2>&1 \
  || aws ecr create-repository --repository-name "${REPO_NAME}" --region "${AWS_REGION}" >/dev/null

# --- 2. Authenticate Docker to ECR ------------------------------------------
echo ">> Logging in to ECR..."
aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${REGISTRY}"

# --- 3. Build (for linux/amd64, which is what Fargate runs) -----------------
echo ">> Building image..."
docker build --platform linux/amd64 -t "${IMAGE_URI}" .

# --- 4. Push ----------------------------------------------------------------
echo ">> Pushing image..."
docker push "${IMAGE_URI}"

echo ">> Done. Pushed: ${IMAGE_URI}"
