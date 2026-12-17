# Les valeurs sont générées de façon éphémère et écrites en « write-only » :
# elles n'apparaissent ni dans le code, ni dans le plan, ni dans l'état Terraform.

ephemeral "random_password" "secret" {
  for_each = toset(["jwt", "ui"])
  length   = 64
  special  = false
}

resource "aws_secretsmanager_secret" "jwt" {
  name                    = "${var.project}/jwt-secret"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "jwt" {
  secret_id                = aws_secretsmanager_secret.jwt.id
  secret_string_wo         = ephemeral.random_password.secret["jwt"].result
  secret_string_wo_version = 1
}

resource "aws_secretsmanager_secret" "ui" {
  name                    = "${var.project}/ui-secret-key"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "ui" {
  secret_id                = aws_secretsmanager_secret.ui.id
  secret_string_wo         = ephemeral.random_password.secret["ui"].result
  secret_string_wo_version = 1
}
