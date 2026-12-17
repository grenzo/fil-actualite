locals {
  namespace = "${var.project}.internal"
  url       = { for name in ["users", "posts", "feed"] : name => "http://${name}.${local.namespace}:5000" }

  # Variables propres à chaque service ; les secrets viennent de security/ecs-secrets.json.tftpl.
  services = {
    ui = {
      USERS_URL       = local.url.users
      POSTS_URL       = local.url.posts
      FEED_URL        = local.url.feed
      SERVICE_TIMEOUT = "5"
      COOKIE_SECURE   = tostring(local.https)
    }
    users = {
      USERS_TABLE = aws_dynamodb_table.users.name
    }
    posts = {
      POSTS_TABLE   = aws_dynamodb_table.posts.name
      PHOTOS_BUCKET = aws_s3_bucket.photos.bucket
    }
    feed = {
      FEED_TABLE = aws_dynamodb_table.feed.name
      POSTS_URL  = local.url.posts
    }
  }

  ecs_secrets = jsondecode(templatefile("${path.module}/security/ecs-secrets.json.tftpl", {
    jwt_secret_arn = aws_secretsmanager_secret.jwt.arn
    ui_secret_arn  = aws_secretsmanager_secret.ui.arn
  }))
}

resource "aws_ecs_cluster" "main" {
  name = var.project

  setting {
    name  = "containerInsights"
    value = "disabled" # Container Insights est facturé : désactivé pour rester dans le budget
  }
}

resource "aws_cloudwatch_log_group" "service" {
  for_each          = local.services
  name              = "/ecs/${var.project}/${each.key}"
  retention_in_days = 14
}

# Découverte de services : users.fil-actualite.internal, posts..., feed... dans le VPC.
resource "aws_service_discovery_private_dns_namespace" "main" {
  name = local.namespace
  vpc  = aws_vpc.main.id
}

resource "aws_service_discovery_service" "service" {
  for_each = local.services
  name     = each.key

  dns_config {
    namespace_id   = aws_service_discovery_private_dns_namespace.main.id
    routing_policy = "MULTIVALUE"

    dns_records {
      type = "A"
      ttl  = 10
    }
  }
}

resource "aws_ecs_task_definition" "service" {
  for_each                 = local.services
  family                   = "${var.project}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = local.execution_role_arn[each.key]
  task_role_arn            = local.task_role_arn[each.key]

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name         = each.key
    image        = "${aws_ecr_repository.service[each.key].repository_url}:${var.image_tag}"
    essential    = true
    portMappings = [{ containerPort = 5000, protocol = "tcp" }]
    environment = [
      for key, value in merge(each.value, { AWS_DEFAULT_REGION = var.region }) :
      { name = key, value = value }
    ]
    secrets = local.ecs_secrets[each.key]
    healthCheck = {
      command     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=2)"]
      interval    = 15
      timeout     = 5
      retries     = 3
      startPeriod = 20
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.service[each.key].name
        awslogs-region        = var.region
        awslogs-stream-prefix = each.key
      }
    }
  }])
}

resource "aws_ecs_service" "service" {
  for_each        = local.services
  name            = each.key
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.service[each.key].arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.service[each.key].id]
    assign_public_ip = false
  }

  service_registries {
    registry_arn = aws_service_discovery_service.service[each.key].arn
  }

  dynamic "load_balancer" {
    for_each = each.key == "ui" ? [1] : []
    content {
      target_group_arn = aws_lb_target_group.ui.arn
      container_name   = "ui"
      container_port   = 5000
    }
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  depends_on = [aws_lb_listener.http, aws_nat_gateway.main]
}
