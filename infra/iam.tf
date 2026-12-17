# Un rôle d'exécution (démarrage, journaux, secrets) et un rôle de tâche (appels AWS) par service.
# Avec AWS Academy, la création de rôles est interdite : lab_role_arn remplace alors les deux.

locals {
  create_roles = var.lab_role_arn == ""

  execution_policies = jsondecode(templatefile("${path.module}/security/execution-policies.json.tftpl", {
    jwt_secret_arn = aws_secretsmanager_secret.jwt.arn
    ui_secret_arn  = aws_secretsmanager_secret.ui.arn
  }))

  runtime_policies = jsondecode(templatefile("${path.module}/security/runtime-policies.json.tftpl", {
    users_table_arn   = aws_dynamodb_table.users.arn
    posts_table_arn   = aws_dynamodb_table.posts.arn
    feed_table_arn    = aws_dynamodb_table.feed.arn
    photos_bucket_arn = aws_s3_bucket.photos.arn
  }))

  execution_role_arn = {
    for name in keys(local.services) :
    name => local.create_roles ? aws_iam_role.execution[name].arn : var.lab_role_arn
  }
  task_role_arn = {
    for name in keys(local.services) :
    name => local.create_roles ? aws_iam_role.task[name].arn : var.lab_role_arn
  }
}

data "aws_iam_policy_document" "ecs_tasks_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "execution" {
  for_each           = local.create_roles ? local.services : {}
  name               = "${var.project}-${each.key}-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  for_each   = aws_iam_role.execution
  role       = each.value.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "execution_secrets" {
  for_each = aws_iam_role.execution
  name     = "secrets"
  role     = each.value.name
  policy   = jsonencode(local.execution_policies[each.key])
}

resource "aws_iam_role" "task" {
  for_each           = local.create_roles ? local.services : {}
  name               = "${var.project}-${each.key}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

# UI n'a aucune politique : il ne parle qu'aux autres services, en HTTP.
resource "aws_iam_role_policy" "task_data" {
  for_each = { for name, role in aws_iam_role.task : name => role if contains(keys(local.runtime_policies), name) }
  name     = "data"
  role     = each.value.name
  policy   = jsonencode(local.runtime_policies[each.key])
}
