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

resource "aws_s3_bucket" "photos" {
  bucket        = "${var.project}-photos-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "photos" {
  bucket                  = aws_s3_bucket.photos.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "photos" {
  bucket = aws_s3_bucket.photos.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "photos" {
  bucket = aws_s3_bucket.photos.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}
