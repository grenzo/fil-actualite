data "aws_caller_identity" "current" {}

resource "aws_dynamodb_table" "users" {
  name         = "${var.project}-users"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }
}

resource "aws_dynamodb_table" "posts" {
  name         = "${var.project}-posts"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "author_id"
  range_key    = "created_at"

  attribute {
    name = "author_id"
    type = "N"
  }

  attribute {
    name = "created_at"
    type = "S"
  }

  attribute {
    name = "id"
    type = "N"
  }

  # Lecture d'une publication par son identifiant, pour GET /posts/{id}/image.
  global_secondary_index {
    name            = "by-id"
    projection_type = "ALL"

    key_schema {
      attribute_name = "id"
      key_type       = "HASH"
    }
  }
}

resource "aws_dynamodb_table" "feed" {
  name         = "${var.project}-feed"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "follower_id"
  range_key    = "followed_id"

  attribute {
    name = "follower_id"
    type = "N"
  }

  attribute {
    name = "followed_id"
    type = "N"
  }
}

# AWS Academy interdit à Terraform de lire certains réglages S3 (verrouillage d'objets) :
# photos_bucket permet alors de fournir un bucket créé à part, que Terraform se contente de lire.
locals {
  create_bucket      = var.photos_bucket == ""
  photos_bucket_name = local.create_bucket ? aws_s3_bucket.photos[0].bucket : data.aws_s3_bucket.photos[0].bucket
  photos_bucket_arn  = local.create_bucket ? aws_s3_bucket.photos[0].arn : data.aws_s3_bucket.photos[0].arn
}

data "aws_s3_bucket" "photos" {
  count  = local.create_bucket ? 0 : 1
  bucket = var.photos_bucket
}

resource "aws_s3_bucket" "photos" {
  count         = local.create_bucket ? 1 : 0
  bucket        = "${var.project}-photos-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "photos" {
  count                   = local.create_bucket ? 1 : 0
  bucket                  = aws_s3_bucket.photos[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "photos" {
  count  = local.create_bucket ? 1 : 0
  bucket = aws_s3_bucket.photos[0].id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "photos" {
  count  = local.create_bucket ? 1 : 0
  bucket = aws_s3_bucket.photos[0].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}
