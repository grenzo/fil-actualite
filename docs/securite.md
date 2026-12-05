# Sécurité de Users et UI

## Version locale

Users utilise scrypt pour les mots de passe, des contraintes d'unicité sur les noms et e-mails, et des requêtes SQL paramétrées. L'ancien mot de passe est exigé pour le modifier. Les réponses publiques n'incluent ni e-mail ni hachage. Les jetons JWT HS256 expirent après une heure ; signature, expiration et identité sont vérifiées dans le même `auth.py` pour les quatre services.

UI conserve le JWT uniquement dans un cookie `HttpOnly`, `SameSite=Lax`. Les formulaires, y compris connexion et déconnexion, nécessitent un jeton CSRF lié à la session signée. Le cookie de session ne contient pas le JWT. Les mots de passe ne sont ni conservés dans cette session ni réaffichés après une erreur. La déconnexion supprime le cookie ; les JWT déjà copiés restent valides jusqu'à leur expiration, conformément à l'architecture retenue.

Jinja échappe les textes. La politique CSP limite les ressources et formulaires à la même origine, interdit l'inclusion dans une iframe et les objets embarqués. Les pages authentifiées ne sont pas mises en cache. Les photos passent par UI, sont limitées à 5 Mio et à JPEG, PNG ou WebP. Posts doit également vérifier le contenu réel des fichiers avant stockage.

Les conteneurs Users et UI tournent sans utilisateur root, sans capacités Linux ajoutées et avec `no-new-privileges`. Seul UI publie un port sur `127.0.0.1:8000`. Les secrets sont injectés séparément : `UI_SECRET_KEY` n'est transmis qu'à UI. La configuration échoue au démarrage si les secrets de Users ou UI sont absents ou trop courts.

## Préparation AWS avec Enzo

Le déploiement ne commence qu'après les étapes locales A à E avec les API réelles. Les fragments dans `infra/security/` sont destinés à la définition des tâches ECS et des politiques IAM d'Enzo ; ils ne créent aucune ressource et ne contiennent aucun secret.

Stocker deux valeurs distinctes dans Secrets Manager : le secret JWT commun et le secret de session de UI. Les référencer dans le champ ECS `secrets` avec leurs ARN, plutôt que dans les valeurs Terraform ou l'image. Le rôle d'exécution de chaque tâche lit seulement les secrets de son conteneur. Un changement de valeur nécessite un nouveau déploiement des tâches, comme le précise la [documentation ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/secrets-envvar-secrets-manager.html).

Le rôle d'exécution sert au démarrage des conteneurs, aux journaux et à l'injection des secrets. Le rôle de tâche sert aux appels applicatifs AWS. Prévoir un rôle par service et une relation de confiance avec `ecs-tasks.amazonaws.com`, limitée au compte avec `aws:SourceAccount`. Les [rôles de tâche ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html) décrivent cette séparation.

| Service | Autorisations du rôle de tâche après migration des données |
| --- | --- |
| UI | Aucune autorisation DynamoDB ou S3 ; appels HTTP uniquement |
| Users | Lecture, création, modification et requêtes sur sa seule table et ses index |
| Posts | Création et lecture sur sa table ; lecture et écriture dans le préfixe photo du bucket privé |
| Feed | Lecture, ajout et suppression sur sa table d'abonnements |

`runtime-policies.json.tftpl` précise les actions et ressources, sans autorisation globale. Ajuster les accès aux index à l'adaptateur DynamoDB retenu par chaque service. L'adaptateur Users reste à réaliser pendant le palier données, en appui avec Felipe ; SQLite est volontairement conservé pour la version locale.

### Réseau et HTTPS

| Destination | Entrée autorisée | Source |
| --- | --- | --- |
| Répartiteur de charge | TCP 443 | Navigateur |
| UI | TCP 5000 | Groupe de sécurité du répartiteur |
| Users | TCP 5000 | Groupe de sécurité de UI |
| Feed | TCP 5000 | Groupe de sécurité de UI |
| Posts | TCP 5000 | Groupes de sécurité de UI et Feed |

Les tâches restent en sous-réseaux privés, sans adresse IP publique. Prévoir l'accès sortant HTTPS nécessaire à ECR, CloudWatch, Secrets Manager, DynamoDB et S3, via les endpoints VPC ou le routage validé avec Enzo. Le bucket photo reste privé et est lu par Posts ; UI relaie ses réponses.

Configurer le certificat du répartiteur, `COOKIE_SECURE=true` dans UI et la terminaison HTTPS avant publication. Cela active également HSTS. Les groupes de sécurité, rôles, ARN et fragments ECS restent à intégrer et à vérifier sur l'infrastructure cible ; aucun déploiement AWS n'a été exécuté pour cette partie locale.
