#!/usr/bin/env bash
# Crée les dépôts ECR, y pousse les quatre images, puis déploie le reste de l'infrastructure.
# Les arguments sont transmis à Terraform, par exemple : ./deploy.sh -var lab_role_arn=arn:aws:iam::123:role/LabRole
set -euo pipefail
cd "$(dirname "$0")"

tag="${IMAGE_TAG:-$(git rev-parse --short HEAD)}"
terraform init -input=false
terraform apply -input=false -target=aws_ecr_repository.service "$@"

registry="$(terraform output -raw ecr_registry)"
aws ecr get-login-password --region "$(terraform output -raw region)" \
  | docker login --username AWS --password-stdin "$registry"

for service in ui users posts feed; do
  image="$registry/$(terraform output -raw project)/$service:$tag"
  docker build --platform linux/amd64 -t "$image" "../$service"
  docker push "$image"
done

terraform apply -input=false -var "image_tag=$tag" "$@"
echo "Application disponible sur : $(terraform output -raw url)"
