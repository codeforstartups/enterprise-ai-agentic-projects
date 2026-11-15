#############################################
# MCP Integration Platform — core infrastructure
#############################################

locals {
  name = "${var.project_name}-${var.environment}"
}

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "main" {
  description         = "${local.name} key"
  enable_key_rotation = true
}

# ---------- Inbound auth (Cognito) ----------
resource "aws_cognito_user_pool" "main" {
  name                     = "${local.name}-pool"
  auto_verified_attributes = ["email"]
}

resource "aws_cognito_resource_server" "api" {
  identifier   = "mcp"
  name         = "${local.name}-rs"
  user_pool_id = aws_cognito_user_pool.main.id

  scope {
    scope_name        = "invoke"
    scope_description = "Invoke MCP tools"
  }
}

resource "aws_cognito_user_pool_client" "spa" {
  name                                 = "${local.name}-spa"
  user_pool_id                         = aws_cognito_user_pool.main.id
  generate_secret                      = false
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_scopes                 = ["mcp/invoke", "openid", "email"]
  callback_urls                        = ["http://localhost:3000/api/auth/callback"]
  supported_identity_providers         = ["COGNITO"]
  depends_on                           = [aws_cognito_resource_server.api]
}

# ---------- Outbound credentials (Salesforce) ----------
resource "aws_secretsmanager_secret" "salesforce" {
  name       = "${local.name}/salesforce-oauth"
  kms_key_id = aws_kms_key.main.arn
}

resource "aws_secretsmanager_secret_version" "salesforce" {
  secret_id = aws_secretsmanager_secret.salesforce.id
  secret_string = jsonencode({
    client_id = var.salesforce_oauth_client_id
    # client_secret + refresh tokens are written by AgentCore Identity at runtime
    note = "AgentCore Identity manages per-user delegated tokens; this holds the connected-app config."
  })
}

# ---------- Idempotency + audit ----------
resource "aws_dynamodb_table" "audit" {
  name         = "${local.name}-audit"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "idempotency_key"

  attribute {
    name = "idempotency_key"
    type = "S"
  }
  attribute {
    name = "actor"
    type = "S"
  }
  global_secondary_index {
    name            = "by_actor"
    hash_key        = "actor"
    projection_type = "ALL"
  }
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.main.arn
  }
}

# ---------- Gateway / MCP adapter role ----------
resource "aws_iam_role" "gateway" {
  name = "${local.name}-gateway-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = ["bedrock.amazonaws.com", "lambda.amazonaws.com"] }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "gateway" {
  name = "${local.name}-gateway-policy"
  role = aws_iam_role.gateway.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = "*" },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = aws_secretsmanager_secret.salesforce.arn },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query"], Resource = [aws_dynamodb_table.audit.arn, "${aws_dynamodb_table.audit.arn}/index/*"] },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = aws_kms_key.main.arn }
    ]
  })
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/pinpole/${local.name}"
  retention_in_days = var.log_retention_days
}

# AGENTCORE: AgentCore Gateway (MCP endpoint + tool discovery) and AgentCore
# Identity (outbound OAuth + Salesforce credential provider) are configured via
# the AgentCore toolkit / CLI using the role, secret and audit table above.
# Inbound JWT authorizer: discoveryUrl = Cognito OIDC, allowedClients = [spa].
resource "null_resource" "agentcore_gateway" {
  triggers = {
    role       = aws_iam_role.gateway.arn
    secret     = aws_secretsmanager_secret.salesforce.arn
    audit      = aws_dynamodb_table.audit.arn
    user_pool  = aws_cognito_user_pool.main.id
    spa_client = aws_cognito_user_pool_client.spa.id
  }
}
