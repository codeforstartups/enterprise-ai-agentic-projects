#!/usr/bin/env bash
#
# Build the ARM64 agent image, push to ECR, and register/update the AgentCore runtime.
# Invoked by Terraform (null_resource.agentcore_runtime) when deploy_agent=true, but
# also runnable by hand. Requires: docker (with buildx), aws CLI v2, and the AgentCore
# starter toolkit CLI (`pip install bedrock-agentcore-starter-toolkit`).
#
# Env (Terraform sets these; export them yourself for a manual run):
#   AWS_REGION ECR_REPO_URL AGENT_NAME EXECUTION_ROLE_ARN KNOWLEDGE_BASE_ID
#   GENERATION_MODEL_ID RERANK_MODEL_ID METADATA_TABLE AGENT_SRC_DIR
set -euo pipefail

: "${AWS_REGION:?}" "${ECR_REPO_URL:?}" "${AGENT_NAME:?}" "${EXECUTION_ROLE_ARN:?}"
: "${KNOWLEDGE_BASE_ID:?}" "${GENERATION_MODEL_ID:?}" "${RERANK_MODEL_ID:?}"
: "${METADATA_TABLE:?}" "${AGENT_SRC_DIR:?}"

REGISTRY="${ECR_REPO_URL%/*}"
TAG="${IMAGE_TAG:-latest}"
IMAGE="${ECR_REPO_URL}:${TAG}"

echo "==> Logging in to ECR: ${REGISTRY}"
aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${REGISTRY}"

echo "==> Building ARM64 image: ${IMAGE}"
docker buildx build --platform linux/arm64 -t "${IMAGE}" --push "${AGENT_SRC_DIR}"

echo "==> Registering AgentCore runtime: ${AGENT_NAME}"
if command -v agentcore >/dev/null 2>&1; then
  # Starter-toolkit path (fastest). configure is idempotent; launch creates/updates
  # the runtime and its endpoint, and waits for READY.
  pushd "${AGENT_SRC_DIR}" >/dev/null
  agentcore configure \
    --name "${AGENT_NAME}" \
    --entrypoint app.py \
    --execution-role "${EXECUTION_ROLE_ARN}" \
    --ecr "${ECR_REPO_URL}" \
    --protocol AGUI \
    --region "${AWS_REGION}" \
    --non-interactive || true
  agentcore launch \
    --env KNOWLEDGE_BASE_ID="${KNOWLEDGE_BASE_ID}" \
    --env GENERATION_MODEL_ID="${GENERATION_MODEL_ID}" \
    --env RERANK_MODEL_ID="${RERANK_MODEL_ID}" \
    --env METADATA_TABLE="${METADATA_TABLE}" \
    --env AWS_REGION="${AWS_REGION}"
  popd >/dev/null
else
  cat <<EOF

AgentCore CLI not found. The image is built and pushed to:
  ${IMAGE}

Install the toolkit and finish the runtime registration:
  pip install bedrock-agentcore-starter-toolkit
  agentcore configure --name ${AGENT_NAME} --entrypoint app.py \\
    --execution-role ${EXECUTION_ROLE_ARN} --ecr ${ECR_REPO_URL} \\
    --protocol AGUI --region ${AWS_REGION}
  agentcore launch --env KNOWLEDGE_BASE_ID=${KNOWLEDGE_BASE_ID} \\
    --env GENERATION_MODEL_ID=${GENERATION_MODEL_ID} \\
    --env RERANK_MODEL_ID=${RERANK_MODEL_ID} \\
    --env METADATA_TABLE=${METADATA_TABLE} --env AWS_REGION=${AWS_REGION}

Or create the runtime directly on the control plane:
  aws bedrock-agentcore-control create-agent-runtime \\
    --agent-runtime-name ${AGENT_NAME} \\
    --agent-runtime-artifact '{"containerConfiguration":{"containerUri":"${IMAGE}"}}' \\
    --role-arn ${EXECUTION_ROLE_ARN} \\
    --network-configuration '{"networkMode":"PUBLIC"}' \\
    --protocol-configuration '{"serverProtocol":"AGUI"}' \\
    --region ${AWS_REGION}
EOF
  exit 0
fi

echo "==> Done."
