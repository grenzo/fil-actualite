# Fragments de sécurité ECS

Ces modèles sont à intégrer au Terraform de déploiement avec Enzo. Ils ne constituent pas une infrastructure déployable autonome. Les variables attendent les ARN exacts des ressources du projet ; aucune valeur secrète n'est passée à Terraform.

- `ecs-secrets.json.tftpl` : fragments de définition des conteneurs, un par service. Conserver les autres variables non sensibles de la tâche ; fusionner les listes `environment` et `secrets` sans les écraser.
- `execution-policies.json.tftpl` : droits supplémentaires du rôle d'exécution pour l'injection des secrets, à ajouter aux droits ECR et CloudWatch du socle. Si une clé KMS client est utilisée, ajouter uniquement son droit `kms:Decrypt` sur son ARN, dans ce rôle.
- `runtime-policies.json.tftpl` : politiques des rôles de tâche après migration vers DynamoDB et S3. UI n'a pas de politique d'accès aux données. Le préfixe S3 `photos/` doit être utilisé par l'adaptateur de Posts.

Exemple de lecture d'un modèle :

```hcl
locals {
  ecs_secrets = jsondecode(templatefile("${path.module}/security/ecs-secrets.json.tftpl", {
    jwt_secret_arn = aws_secretsmanager_secret.jwt.arn
    ui_secret_arn  = aws_secretsmanager_secret.ui.arn
  }))
}
```

Les ressources mentionnées sont à définir dans le socle d'infrastructure. Seuls leurs ARN sont référencés ici. La matrice réseau, la répartition des rôles et les étapes d'intégration sont dans [securite.md](../../docs/securite.md).
