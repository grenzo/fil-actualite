# Sécurité

## Version locale

Users utilise scrypt pour les mots de passe, des contraintes d'unicité sur les noms et e-mails, et des requêtes SQL paramétrées. L'ancien mot de passe est exigé pour le modifier. Les réponses publiques n'incluent ni e-mail ni hachage. Les jetons JWT HS256 expirent après une heure ; signature, expiration et identité sont vérifiées dans le même `auth.py` pour les quatre services.

UI conserve le JWT uniquement dans un cookie `HttpOnly`, `SameSite=Lax`. Les formulaires, y compris connexion et déconnexion, nécessitent un jeton CSRF lié à la session signée. Le cookie de session ne contient pas le JWT. Les mots de passe ne sont ni conservés dans cette session ni réaffichés après une erreur. La déconnexion supprime le cookie ; les JWT déjà copiés restent valides jusqu'à leur expiration, conformément à l'architecture retenue.

Jinja échappe les textes. La politique CSP limite les ressources et formulaires à la même origine, interdit l'inclusion dans une iframe et les objets embarqués. Les pages authentifiées ne sont pas mises en cache. Les photos passent par UI, sont limitées à 5 Mo et à JPEG, PNG ou WebP. Posts vérifie ensuite leur contenu réel : signature du format, décodage complet par Pillow, limite de 25 mégapixels contre les bombes de décompression. Le nom d'origine du fichier n'est jamais réutilisé.

Les quatre conteneurs tournent sans utilisateur root, sans capacités Linux ajoutées et avec `no-new-privileges`. Seul UI publie un port sur `127.0.0.1:8000`. Les secrets sont injectés séparément : `UI_SECRET_KEY` n'est transmis qu'à UI. La configuration échoue au démarrage si les secrets de Users ou UI sont absents ou trop courts.

## AWS

Les fragments de `infra/security/` sont lus par le Terraform de `infra/` pour construire les définitions de tâches ECS et les politiques IAM ; ils ne contiennent aucun secret.

Deux valeurs distinctes sont stockées dans Secrets Manager : le secret JWT commun et le secret de session de UI. Terraform les génère de façon éphémère et les écrit en « write-only » : elles n'apparaissent ni dans le code, ni dans le plan, ni dans l'état. Elles sont référencées dans le champ ECS `secrets` avec leurs ARN, plutôt que dans les valeurs Terraform ou l'image. Le rôle d'exécution de chaque tâche lit seulement les secrets de son conteneur. Un changement de valeur nécessite un nouveau déploiement des tâches, comme le précise la [documentation ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/secrets-envvar-secrets-manager.html).

Le rôle d'exécution sert au démarrage des conteneurs, aux journaux et à l'injection des secrets. Le rôle de tâche sert aux appels applicatifs AWS. Chaque service a ses propres rôles, avec une relation de confiance avec `ecs-tasks.amazonaws.com`, limitée au compte avec `aws:SourceAccount`. Les [rôles de tâche ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html) décrivent cette séparation.

| Service | Autorisations du rôle de tâche après migration des données |
| --- | --- |
| UI | Aucune autorisation DynamoDB ou S3 ; appels HTTP uniquement |
| Users | Lecture, création, modification et requêtes sur sa seule table et ses index |
| Posts | Création et lecture sur sa table ; lecture et écriture dans le préfixe photo du bucket privé |
| Feed | Lecture, ajout et suppression sur sa table d'abonnements |

`runtime-policies.json.tftpl` précise les actions et ressources réellement utilisées par chaque adaptateur, sans autorisation globale. Avec AWS Academy, qui interdit de créer des rôles, la variable `lab_role_arn` les remplace par le `LabRole` imposé : la séparation des droits n'est alors plus garantie.

### Réseau et HTTPS

| Destination | Entrée autorisée | Source |
| --- | --- | --- |
| Répartiteur de charge | TCP 443 | Navigateur |
| UI | TCP 5000 | Groupe de sécurité du répartiteur |
| Users | TCP 5000 | Groupe de sécurité de UI |
| Feed | TCP 5000 | Groupe de sécurité de UI |
| Posts | TCP 5000 | Groupes de sécurité de UI et Feed |

En mode `service_discovery=alb` (AWS Academy), les appels internes traversent un répartiteur interne : son groupe de sécurité applique cette même matrice, port par port, et les services n'acceptent que lui. Les tâches restent en sous-réseaux privés, sans adresse IP publique. Elles atteignent ECR, CloudWatch et Secrets Manager par une passerelle NAT, DynamoDB et S3 par des points de terminaison VPC. Le bucket photo reste privé et est lu par Posts ; UI relaie ses réponses.

Fournir `certificate_arn` active l'écouteur HTTPS, la redirection du port 80 et `COOKIE_SECURE=true` dans UI, donc HSTS. Sans certificat, le déploiement reste en HTTP et ne convient qu'à une démonstration.
