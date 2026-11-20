# 00 — Hello Terraform (zero-cost smoke test)

A one-resource stack to verify your AWS auth + Terraform work end-to-end before deploying the real projects. Creates a single encrypted, private S3 bucket. **No standing cost.**

## Prerequisites (on your Mac)
```bash
# AWS CLI + Terraform (if not already installed)
brew install awscli terraform

# Authenticate (pick one)
aws configure                 # access key + secret, or
aws configure sso             # if your org uses IAM Identity Center / SSO

# Verify auth works
aws sts get-caller-identity
```

## Deploy
```bash
cd ~/Desktop/Work/enterprise-ai-agentic-projects/00-hello-terraform
terraform init
terraform plan        # review what will be created
terraform apply       # type 'yes' to confirm
```

Expected output:
```
bucket_name = "nitmonk-tf-hello-<your-account-id>"
account_id  = "<your-account-id>"
region      = "ap-south-1"
```

## Verify
```bash
aws s3 ls | grep nitmonk-tf-hello
```

## Tear down (so nothing lingers)
```bash
terraform destroy     # type 'yes'
```

## Notes
- Default region is `ap-south-1` (Mumbai). Override: `terraform apply -var region=us-east-1`.
- Bucket name is globally unique via your account id, so no collision.
- Once this works, the same `init → plan → apply` flow runs each real project under `NN-project/infra/terraform/` (those create billable resources — review `plan` first, and set `terraform.tfvars` from the `.example`).
