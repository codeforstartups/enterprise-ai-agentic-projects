# Simple OpenAI Agent — FastAPI + Docker + AWS ECR

A minimal FastAPI service that acts as an agent: it takes a **system prompt** and a
**user prompt**, calls OpenAI, and returns the model's reply. Packaged to build a
Docker image and push it to AWS ECR (ready for ECS/Fargate).

## Layout

```
aws-ecs-deployment/
├── app/
│   ├── __init__.py
│   └── main.py            # FastAPI app + OpenAI call
├── scripts/
│   └── push-to-ecr.sh     # Build + push image to ECR
├── Dockerfile
├── .dockerignore
├── .env.example
├── requirements.txt
└── README.md
```

## Run locally

```bash
cd aws-ecs-deployment
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env            # then edit .env and set OPENAI_API_KEY
export $(grep -v '^#' .env | xargs)   # load env vars (bash)

uvicorn app.main:app --reload
```

Open http://localhost:8000/docs for the interactive API.

### Call the agent

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{
    "system_prompt": "You are a geography expert.",
    "user_prompt": "What is the capital of France?"
  }'
```

Response:

```json
{ "model": "gpt-4o-mini", "answer": "The capital of France is Paris." }
```

Endpoints:
- `GET /health` — liveness/readiness probe
- `POST /ask` — `{ user_prompt, system_prompt?, temperature? }` → `{ model, answer }`

## Build the Docker image

```bash
docker build --platform linux/amd64 -t simple-openai-agent .
docker run -p 8000:8000 -e OPENAI_API_KEY=sk-... simple-openai-agent
```

## Push to AWS ECR

Prerequisites: AWS CLI configured (`aws configure`) and Docker running.

```bash
AWS_ACCOUNT_ID=123456789012 \
AWS_REGION=us-east-1 \
REPO_NAME=simple-openai-agent \
./scripts/push-to-ecr.sh v1
```

The script will:
1. Create the ECR repository if it does not exist.
2. Log Docker in to ECR.
3. Build the image for `linux/amd64` (Fargate's architecture).
4. Push it as `<account>.dkr.ecr.<region>.amazonaws.com/<repo>:<tag>`.

### Deploying on ECS

When defining the ECS task, set the container:
- **Image**: the pushed ECR URI
- **Port**: `8000`
- **Environment**: `OPENAI_API_KEY` (ideally from AWS Secrets Manager), `OPENAI_MODEL`
- **Health check path**: `/health`

## Notes

- `OPENAI_API_KEY` is read from the environment and never baked into the image.
  In production, inject it via ECS task secrets / AWS Secrets Manager, not a plain
  env var.
- The container runs as a non-root user and ships a `/health` healthcheck.
