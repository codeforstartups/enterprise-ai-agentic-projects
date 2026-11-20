# AgentCore Runtime requires ARM64 (Graviton). x86 images WILL NOT START.
# Build locally with: docker buildx build --platform linux/arm64 -t <ecr>:latest --push .
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY acl.py rag.py app.py ./

# Non-root for defense in depth.
RUN useradd -m -u 10001 appuser
USER appuser

EXPOSE 8080

# AG-UI contract: /ping (health) + /invocations (SSE) on 8080.
CMD ["python", "app.py"]
