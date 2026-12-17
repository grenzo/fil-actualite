#!/usr/bin/env bash
# Crée les dépôts ECR, y pousse les quatre images, puis déploie le reste de l'infrastructure.
# Les arguments sont transmis à Terraform, par exemple : ./deploy.sh -var lab_role_arn=arn:aws:iam::123:role/LabRole
set -euo pipefail
cd "$(dirname "$0")"

tag="${IMAGE_TAG:-$(git rev-parse --short HEAD)}"
terraform init -input=false
terraform apply -input=false -target=aws_ecr_repository.service "$@"

repositories="$(terraform output -json ecr_repositories)"
registry="$(echo "$repositories" | python3 -c 'import json, sys; print(next(iter(json.load(sys.stdin).values())).split("/")[0])')"
region="$(echo "$registry" | cut -d. -f4)"
aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "$registry"

for service in ui users posts feed; do
  image="$(echo "$repositories" | python3 -c "import json, sys; print(json.load(sys.stdin)['$service'])")"
  docker build --platform linux/amd64 -t "$image:$tag" "../$service"
  docker push "$image:$tag"
done

terraform apply -input=false -var "image_tag=$tag" "$@"
echo "Application disponible sur : $(terraform output -raw url)"
