output "url" {
  description = "Adresse publique de l'application."
  value       = "${local.https ? "https" : "http"}://${aws_lb.main.dns_name}"
}

output "ecr_repositories" {
  description = "Dépôts ECR où pousser les images, par service."
  value       = { for name, repo in aws_ecr_repository.service : name => repo.repository_url }
}

output "cluster" {
  value = aws_ecs_cluster.main.name
}
