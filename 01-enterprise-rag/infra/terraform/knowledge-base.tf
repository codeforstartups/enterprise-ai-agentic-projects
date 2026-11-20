#############################################
# Bedrock Knowledge Base (customer-managed)
# Vector store: existing OpenSearch Serverless collection
# Source:       existing S3 documents bucket
# Chunking:     configurable (FIXED_SIZE | SEMANTIC | HIERARCHICAL | NONE)
# Parsing:      optional FM-based advanced parsing (tables/figures)
#############################################

locals {
  embedding_model_arn = "arn:aws:bedrock:${data.aws_region.current.name}::foundation-model/${var.embedding_model_id}"
  parsing_model_arn   = "arn:aws:bedrock:${data.aws_region.current.name}::foundation-model/${var.parsing_model_id}"

  # Field names Bedrock expects in the AOSS vector index.
  vector_field   = "bedrock-knowledge-base-default-vector"
  text_field     = "AMAZON_BEDROCK_TEXT_CHUNK"
  metadata_field = "AMAZON_BEDROCK_METADATA"
}

# ---------- KB service role ----------
# Trust: only Bedrock KB, with confused-deputy protection scoped to this account
# and to knowledge-base ARNs in this region.
resource "aws_iam_role" "kb" {
  name = "${local.name}-kb-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "bedrock.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:bedrock:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:knowledge-base/*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "kb" {
  name = "${local.name}-kb-policy"
  role = aws_iam_role.kb.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ListModels"
        Effect   = "Allow"
        Action   = ["bedrock:ListFoundationModels", "bedrock:ListCustomModels"]
        Resource = "*"
      },
      {
        Sid    = "InvokeEmbeddingAndParsingModels"
        Effect = "Allow"
        Action = ["bedrock:InvokeModel"]
        Resource = [
          local.embedding_model_arn,
          local.parsing_model_arn,
        ]
      },
      {
        Sid      = "ReadSourceDocuments"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:ListBucket"]
        Resource = [aws_s3_bucket.docs.arn, "${aws_s3_bucket.docs.arn}/*"]
        Condition = {
          StringEquals = { "aws:ResourceAccount" = data.aws_caller_identity.current.account_id }
        }
      },
      {
        Sid      = "VectorStoreAccess"
        Effect   = "Allow"
        Action   = ["aoss:APIAccessAll"]
        Resource = aws_opensearchserverless_collection.vectors.arn
      },
      {
        Sid      = "EncryptDecrypt"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = aws_kms_key.main.arn
      }
    ]
  })
}

# ---------- Vector index bootstrap ----------
# The AWS provider cannot create an OpenSearch Serverless index, so we create it
# with a SigV4-signed call from a small Python script. Runs only when the index
# name or collection changes. Requires: python3 + `pip install opensearch-py boto3 requests-aws4auth`.
resource "null_resource" "vector_index" {
  triggers = {
    collection = aws_opensearchserverless_collection.vectors.id
    index      = var.vector_index_name
    dimensions = var.embedding_dimensions
    script_sha = filesha256("${path.module}/scripts/create_vector_index.py")
  }

  provisioner "local-exec" {
    command = <<-EOT
      python3 ${path.module}/scripts/create_vector_index.py \
        --endpoint '${aws_opensearchserverless_collection.vectors.collection_endpoint}' \
        --region '${data.aws_region.current.name}' \
        --index '${var.vector_index_name}' \
        --dimensions '${var.embedding_dimensions}' \
        --vector-field '${local.vector_field}' \
        --text-field '${local.text_field}' \
        --metadata-field '${local.metadata_field}'
    EOT
  }

  depends_on = [
    aws_opensearchserverless_collection.vectors,
    aws_opensearchserverless_access_policy.data,
  ]
}

# ---------- Knowledge Base ----------
resource "aws_bedrockagent_knowledge_base" "main" {
  name     = "${local.name}-kb"
  role_arn = aws_iam_role.kb.arn

  knowledge_base_configuration {
    type = "VECTOR"
    vector_knowledge_base_configuration {
      embedding_model_arn = local.embedding_model_arn
      embedding_model_configuration {
        bedrock_embedding_model_configuration {
          dimensions          = var.embedding_dimensions
          embedding_data_type = "FLOAT32"
        }
      }
    }
  }

  storage_configuration {
    type = "OPENSEARCH_SERVERLESS"
    opensearch_serverless_configuration {
      collection_arn    = aws_opensearchserverless_collection.vectors.arn
      vector_index_name = var.vector_index_name
      field_mapping {
        vector_field   = local.vector_field
        text_field     = local.text_field
        metadata_field = local.metadata_field
      }
    }
  }

  depends_on = [
    aws_iam_role_policy.kb,
    null_resource.vector_index,
  ]
}

# ---------- Data source (S3 + chunking + parsing) ----------
resource "aws_bedrockagent_data_source" "s3" {
  name              = "${local.name}-s3"
  knowledge_base_id = aws_bedrockagent_knowledge_base.main.id

  data_source_configuration {
    type = "S3"
    s3_configuration {
      bucket_arn              = aws_s3_bucket.docs.arn
      inclusion_prefixes      = var.s3_inclusion_prefixes
      bucket_owner_account_id = data.aws_caller_identity.current.account_id
    }
  }

  # Removing the data source should NOT delete the vectors silently; keep RETAIN
  # so operators run an explicit deletion workflow (see sequence diagram #3).
  data_deletion_policy = "RETAIN"

  vector_ingestion_configuration {

    # --- Advanced parsing (recommended for PDFs with tables/figures) ---
    dynamic "parsing_configuration" {
      for_each = var.enable_advanced_parsing ? [1] : []
      content {
        parsing_strategy = "BEDROCK_FOUNDATION_MODEL"
        bedrock_foundation_model_configuration {
          model_arn = local.parsing_model_arn
        }
      }
    }

    # --- Chunking strategy (IRREVERSIBLE after creation) ---
    chunking_configuration {
      chunking_strategy = var.chunking_strategy

      dynamic "fixed_size_chunking_configuration" {
        for_each = var.chunking_strategy == "FIXED_SIZE" ? [1] : []
        content {
          max_tokens         = var.fixed_chunk_max_tokens
          overlap_percentage = var.fixed_chunk_overlap_percentage
        }
      }

      dynamic "hierarchical_chunking_configuration" {
        for_each = var.chunking_strategy == "HIERARCHICAL" ? [1] : []
        content {
          overlap_tokens = 60
          level_configuration {
            max_tokens = 1500 # parent chunk
          }
          level_configuration {
            max_tokens = 300 # child chunk (retrieved unit)
          }
        }
      }

      dynamic "semantic_chunking_configuration" {
        for_each = var.chunking_strategy == "SEMANTIC" ? [1] : []
        content {
          breakpoint_percentile_threshold = 95
          buffer_size                     = 1
          max_token                       = 300
        }
      }
    }
  }
}
