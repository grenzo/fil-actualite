# Comment UI et Feed trouvent Users, Posts et Feed dans le VPC.
#
# - cloudmap : chaque tâche s'enregistre dans Cloud Map (users.fil-actualite.internal:5000).
# - alb      : un répartiteur de charge interne, non joignable depuis Internet, avec un port
#              par service (5001 Users, 5002 Posts, 5003 Feed). Sert quand Cloud Map est interdit.

locals {
  cloud_map         = var.service_discovery == "cloudmap"
  namespace         = "${var.project}.internal"
  internal_services = ["users", "posts", "feed"]
  internal_port     = { users = 5001, posts = 5002, feed = 5003 }

  url = {
    for name in local.internal_services : name => (
      local.cloud_map
      ? "http://${name}.${local.namespace}:5000"
      : "http://${try(aws_lb.internal[0].dns_name, "")}:${local.internal_port[name]}"
    )
  }

  # Appels autorisés entre services (docs/securite.md).
  internal_calls = {
    "users-from-ui"   = { target = "users", caller = "ui" }
    "feed-from-ui"    = { target = "feed", caller = "ui" }
    "posts-from-ui"   = { target = "posts", caller = "ui" }
    "posts-from-feed" = { target = "posts", caller = "feed" }
  }

  # Groupe cible de chaque service exposé par un répartiteur.
  target_groups = merge(
    { ui = aws_lb_target_group.ui.arn },
    { for name, group in aws_lb_target_group.internal : name => group.arn },
  )
}

# --- Cloud Map ---

resource "aws_service_discovery_private_dns_namespace" "main" {
  count = local.cloud_map ? 1 : 0
  name  = local.namespace
  vpc   = aws_vpc.main.id
}

resource "aws_service_discovery_service" "service" {
  for_each = { for name, env in local.services : name => env if local.cloud_map }
  name     = each.key

  dns_config {
    namespace_id   = aws_service_discovery_private_dns_namespace.main[0].id
    routing_policy = "MULTIVALUE"

    dns_records {
      type = "A"
      ttl  = 10
    }
  }
}

# --- Répartiteur interne ---

resource "aws_security_group" "internal_alb" {
  count       = local.cloud_map ? 0 : 1
  name        = "${var.project}-internal-alb"
  description = "Repartiteur interne entre services"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "internal_alb" {
  for_each                     = { for key, call in local.internal_calls : key => call if !local.cloud_map }
  security_group_id            = aws_security_group.internal_alb[0].id
  referenced_security_group_id = aws_security_group.service[each.value.caller].id
  ip_protocol                  = "tcp"
  from_port                    = local.internal_port[each.value.target]
  to_port                      = local.internal_port[each.value.target]
}

resource "aws_vpc_security_group_egress_rule" "internal_alb" {
  for_each                     = toset(local.cloud_map ? [] : local.internal_services)
  security_group_id            = aws_security_group.internal_alb[0].id
  referenced_security_group_id = aws_security_group.service[each.key].id
  ip_protocol                  = "tcp"
  from_port                    = 5000
  to_port                      = 5000
}

resource "aws_lb" "internal" {
  count              = local.cloud_map ? 0 : 1
  name               = "${var.project}-internal"
  internal           = true
  load_balancer_type = "application"
  security_groups    = [aws_security_group.internal_alb[0].id]
  subnets            = aws_subnet.private[*].id
}

resource "aws_lb_target_group" "internal" {
  for_each    = toset(local.cloud_map ? [] : local.internal_services)
  name        = "${var.project}-${each.key}"
  port        = 5000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = aws_vpc.main.id

  health_check {
    path    = "/health"
    matcher = "200"
  }
}

resource "aws_lb_listener" "internal" {
  for_each          = aws_lb_target_group.internal
  load_balancer_arn = aws_lb.internal[0].arn
  port              = local.internal_port[each.key]
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = each.value.arn
  }
}
