# Matrice de docs/securite.md : seul le répartiteur est joignable depuis Internet.

resource "aws_security_group" "alb" {
  name        = "${var.project}-alb"
  description = "Repartiteur de charge public"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "alb" {
  for_each          = toset(local.https ? ["80", "443"] : ["80"])
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = tonumber(each.key)
  to_port           = tonumber(each.key)
}

resource "aws_vpc_security_group_egress_rule" "alb_to_ui" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.service["ui"].id
  ip_protocol                  = "tcp"
  from_port                    = 5000
  to_port                      = 5000
}

resource "aws_security_group" "service" {
  for_each    = local.services
  name        = "${var.project}-${each.key}"
  description = "Service ${each.key}"
  vpc_id      = aws_vpc.main.id
}

# Sortie libre : HTTPS vers les services AWS et HTTP interne entre services.
resource "aws_vpc_security_group_egress_rule" "service" {
  for_each          = local.services
  security_group_id = aws_security_group.service[each.key].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

locals {
  # Qui peut appeler qui, sur le port 5000.
  allowed_callers = {
    "ui-from-alb"     = { target = "ui", source = aws_security_group.alb.id }
    "users-from-ui"   = { target = "users", source = aws_security_group.service["ui"].id }
    "feed-from-ui"    = { target = "feed", source = aws_security_group.service["ui"].id }
    "posts-from-ui"   = { target = "posts", source = aws_security_group.service["ui"].id }
    "posts-from-feed" = { target = "posts", source = aws_security_group.service["feed"].id }
  }
}

resource "aws_vpc_security_group_ingress_rule" "service" {
  for_each                     = local.allowed_callers
  security_group_id            = aws_security_group.service[each.value.target].id
  referenced_security_group_id = each.value.source
  ip_protocol                  = "tcp"
  from_port                    = 5000
  to_port                      = 5000
}
