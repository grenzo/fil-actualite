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
  # Qui peut entrer dans chaque service, sur le port 5000 : directement avec Cloud Map,
  # ou uniquement via le répartiteur interne, qui filtre lui-même les appelants.
  allowed_callers = merge(
    { "ui-from-alb" = { target = "ui", source = aws_security_group.alb.id } },
    {
      for key, call in local.internal_calls : key => {
        target = call.target
        source = aws_security_group.service[call.caller].id
      } if local.cloud_map
    },
    {
      for name in local.internal_services : "${name}-from-internal-alb" => {
        target = name
        source = aws_security_group.internal_alb[0].id
      } if !local.cloud_map
    },
  )
}

resource "aws_vpc_security_group_ingress_rule" "service" {
  for_each                     = local.allowed_callers
  security_group_id            = aws_security_group.service[each.value.target].id
  referenced_security_group_id = each.value.source
  ip_protocol                  = "tcp"
  from_port                    = 5000
  to_port                      = 5000
}
