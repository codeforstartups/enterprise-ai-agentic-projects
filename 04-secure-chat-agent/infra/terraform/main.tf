#############################################
# Secure Chat Agent — Cognito + Cedar + data
#############################################

locals {
  name = "${var.project_name}-${var.environment}"
}

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "main" {
  description         = "${local.name} key"
  enable_key_rotation = true
}

# ---------- Cognito: RBAC groups + ABAC custom attributes + scopes ----------
resource "aws_cognito_user_pool" "main" {
  name                     = "${local.name}-pool"
  auto_verified_attributes = ["email"]
  mfa_configuration        = "OPTIONAL"

  software_token_mfa_configuration {
    enabled = true
  }

  schema {
    name                = "tenant_id"
    attribute_data_type = "String"
    mutable             = true
    string_attribute_constraints {
      min_length = 1
      max_length = 64
    }
  }
  schema {
    name                = "department"
    attribute_data_type = "String"
    mutable             = true
    string_attribute_constraints {
      min_length = 1
      max_length = 64
    }
  }
  schema {
    name                = "region"
    attribute_data_type = "String"
    mutable             = true
    string_attribute_constraints {
      min_length = 1
      max_length = 64
    }
  }
  schema {
    name                = "clearance"
    attribute_data_type = "String"
    mutable             = true
    string_attribute_constraints {
      min_length = 1
      max_length = 32
    }
  }
}

resource "aws_cognito_user_group" "groups" {
  for_each     = toset(var.groups)
  name         = each.value
  user_pool_id = aws_cognito_user_pool.main.id
}

resource "aws_cognito_resource_server" "api" {
  identifier   = "enterprise"
  name         = "${local.name}-rs"
  user_pool_id = aws_cognito_user_pool.main.id

  scope {
    scope_name        = "read"
    scope_description = "Read"
  }
  scope {
    scope_name        = "chat"
    scope_description = "Chat"
  }
  scope {
    scope_name        = "write"
    scope_description = "Write / tool execution"
  }
}

resource "aws_cognito_user_pool_client" "spa" {
  name                                 = "${local.name}-spa"
  user_pool_id                         = aws_cognito_user_pool.main.id
  generate_secret                      = false
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_scopes                 = ["enterprise/read", "enterprise/chat", "enterprise/write", "openid", "email"]
  callback_urls                        = var.cognito_callback_urls
  supported_identity_providers         = ["COGNITO"]
  explicit_auth_flows                  = ["ALLOW_REFRESH_TOKEN_AUTH", "ALLOW_USER_SRP_AUTH"]
  depends_on                           = [aws_cognito_resource_server.api]
}

# ---------- Verified Permissions (Cedar) policy store ----------
resource "aws_verifiedpermissions_policy_store" "main" {
  validation_settings {
    mode = "STRICT"
  }
  description = "${local.name} RBAC + ABAC + ACL policy store"
}

# Example Cedar policy: deny cross-tenant; allow FinanceAnalyst to read Finance docs in same tenant
resource "aws_verifiedpermissions_policy" "finance_read" {
  policy_store_id = aws_verifiedpermissions_policy_store.main.policy_store_id
  definition {
    static {
      description = "FinanceAnalyst may read Finance docs within own tenant"
      statement   = <<-CEDAR
        permit(
          principal in Role::"FinanceAnalyst",
          action    == Action::"ReadDocument",
          resource
        )
        when {
          principal.tenant_id == resource.tenant_id &&
          resource.department == "Finance"
        };
      CEDAR
    }
  }
}

# ---------- ACL + conversations ----------
resource "aws_dynamodb_table" "acl" {
  name         = "${local.name}-acl"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "resource_id" # DOC#<id>
  range_key    = "principal"   # USER#<id> | GROUP#<name>

  attribute {
    name = "resource_id"
    type = "S"
  }
  attribute {
    name = "principal"
    type = "S"
  }
  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.main.arn
  }
}

resource "aws_dynamodb_table" "conversations" {
  name         = "${local.name}-conversations"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk" # TENANT#<id>#USER#<id>
  range_key    = "sk" # TS#<iso>

  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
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

# ---------- Agent role ----------
resource "aws_iam_role" "agent" {
  name = "${local.name}-agent-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = ["bedrock.amazonaws.com", "lambda.amazonaws.com"] }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "agent" {
  name = "${local.name}-agent-policy"
  role = aws_iam_role.agent.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:ApplyGuardrail"], Resource = "*" },
      { Effect = "Allow", Action = ["verifiedpermissions:IsAuthorized", "verifiedpermissions:IsAuthorizedWithToken"], Resource = aws_verifiedpermissions_policy_store.main.arn },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = [aws_dynamodb_table.acl.arn, aws_dynamodb_table.conversations.arn] },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = aws_kms_key.main.arn }
    ]
  })
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/pinpole/${local.name}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}

# AGENTCORE: configure the AgentCore Runtime inbound JWT authorizer with
# discoveryUrl = Cognito OIDC config, allowedClients = [spa client id],
# allowedScopes = enterprise/read, enterprise/chat. Hook documents the handoff.
resource "null_resource" "agentcore_jwt" {
  triggers = {
    user_pool = aws_cognito_user_pool.main.id
    client    = aws_cognito_user_pool_client.spa.id
    store     = aws_verifiedpermissions_policy_store.main.policy_store_id
  }
}
