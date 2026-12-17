# Fragments de sécurité ECS

Ces modèles, écrits avec Alex, sont lus par le Terraform de `infra/` avec `templatefile`. Ils ne contiennent que des ARN, jamais de valeur secrète.

- `ecs-secrets.json.tftpl` : secrets injectés dans chaque conteneur depuis Secrets Manager. UI reçoit `JWT_SECRET` et `UI_SECRET_KEY`, les autres services seulement `JWT_SECRET`.
- `execution-policies.json.tftpl` : droits ajoutés au rôle d'exécution de chaque service pour lire ses seuls secrets, en plus de `AmazonECSTaskExecutionRolePolicy`.
- `runtime-policies.json.tftpl` : droits des rôles de tâche, limités aux actions réellement utilisées par chaque adaptateur DynamoDB ou S3. UI n'en a aucun.

Toute nouvelle opération dans un `storage.py` ou dans `posts/images.py` doit être ajoutée ici, sinon le service reçoit un `AccessDenied` sur AWS.
