aws login --profile nitmonk 

aws sts get-caller-identity --profile nitmonk

$env:AWS_REGION = "us-east-1"

$env:AWS_ACCOUNT_ID = (aws sts get-caller-identity --profile nitmonk-v2 --query Account --output text)

$env:ECR_URI = "$($env:AWS_ACCOUNT_ID).dkr.ecr.$($env:AWS_REGION).amazonaws.com/nitmonk-rag-agents"


aws ecr get-login-password --profile nitmonk --region $env:AWS_REGION | docker login --username AWS --password-stdin "$($env:AWS_ACCOUNT_ID).dkr.ecr.$($env:AWS_REGION).amazonaws.com"

docker buildx build --platform linux/amd64 --load -t nitmonk-rag-agents:latest .

docker tag nitmonk-rag-agents:latest "$($env:ECR_URI):latest"

docker push "$($env:ECR_URI):latest"