# Rapport de projet : Fil d'actualité

Projet de Cloud Computing, Polytech 2026-2027. Équipe : Abdallah Alex, Falcao Felipe, Caramella Enzo.

## 1. Objectif

Réaliser un petit réseau social découpé en microservices, d'abord en local avec Docker Compose, puis sur AWS. Un utilisateur crée un compte, publie des textes avec ou sans photo, suit d'autres utilisateurs et consulte leurs publications dans un fil, de la plus récente à la plus ancienne.

## 2. Fonctionnalités livrées

| Fonctionnalité | Détail |
| --- | --- |
| Comptes | Inscription, connexion, déconnexion, changement de mot de passe |
| Publications | Texte de 1 à 5 000 caractères, photo facultative (JPEG, PNG, WebP, 5 Mo maximum) |
| Profils | Page de profil avec les publications de l'utilisateur |
| Recherche | Recherche d'utilisateurs par nom et de mots dans les publications |
| Abonnements | Suivre et ne plus suivre, liste de ses abonnements |
| Fil | Publications des comptes suivis, de la plus récente à la plus ancienne, avec les photos |

Les commentaires, les likes et la messagerie sont hors périmètre.

## 3. Architecture

```mermaid
flowchart LR
    N[Navigateur] --> UI
    UI --> U[Users]
    UI --> P[Posts]
    UI --> F[Feed]
    F --> P
    U --> UD[(Comptes)]
    P --> PD[(Publications)]
    P --> PH[(Photos)]
    F --> FD[(Abonnements)]
```

Quatre services Flask indépendants, chacun dans son conteneur :

| Service | Rôle | Données |
| --- | --- | --- |
| UI | Pages HTML ; seul service joignable par le navigateur | Aucune |
| Users | Comptes, mots de passe hachés, émission des jetons JWT | Comptes |
| Posts | Création et lecture des publications, stockage des photos | Publications et photos |
| Feed | Abonnements et construction du fil | Abonnements |

Deux règles guident tout le projet :

1. **Le navigateur ne parle qu'à UI.** UI appelle ensuite les autres services sur le réseau interne.
2. **Chaque service possède ses données.** Aucun service ne lit la base d'un autre ; il passe par son API.

Pour afficher le fil, UI demande le fil à Feed. Feed lit la liste des comptes suivis, demande leurs publications à Posts, puis renvoie le résultat trié. UI récupère enfin les noms des auteurs auprès de Users.

## 4. Technologies

| Besoin | En local | Sur AWS |
| --- | --- | --- |
| Langage et cadre | Python 3.12, Flask, Gunicorn | Identique |
| Exécution | Docker Compose | ECS Fargate |
| Données | SQLite, une base par service | DynamoDB, une table par service |
| Photos | Volume Docker | Bucket S3 privé |
| Secrets | Fichier `.env` non versionné | Secrets Manager |
| Communication interne | Réseau Docker (`http://posts:5000`) | Cloud Map, ou répartiteur interne sur AWS Academy |
| Point d'entrée | `localhost:8000` | Répartiteur de charge (ALB) |
| Infrastructure | — | Terraform |
| Intégration continue | GitHub Actions | — |

Le même code tourne dans les deux environnements. Chaque service choisit son stockage selon les variables d'environnement : SQLite par défaut, DynamoDB si `USERS_TABLE`, `POSTS_TABLE` ou `FEED_TABLE` est définie. De même, `PHOTOS_BUCKET` fait passer les photos du disque à S3.

## 5. Sécurité

- **Mots de passe** hachés avec scrypt, jamais renvoyés par l'API.
- **Jeton JWT** signé (HS256), valable une heure, vérifié par le même fichier `auth.py` dans les quatre services.
- **Cookie** `HttpOnly` et `SameSite=Lax` : le jeton est inaccessible au JavaScript de la page.
- **Protection CSRF** sur tous les formulaires et politique CSP restrictive.
- **Photos vérifiées** : format reconnu à sa signature, image entièrement décodée, taille et nombre de pixels limités.
- **Conteneurs** sans utilisateur root et sans capacités Linux.
- **Sur AWS** : services dans des sous-réseaux privés, un rôle IAM aux droits minimaux par service, secrets générés par Terraform sans jamais apparaître dans le code ni dans l'état, bucket S3 privé et chiffré.

## 6. Tests et qualité

- **97 tests automatiques** avec pytest : règles de chaque service, sécurité de l'interface et versions DynamoDB et S3 simulées avec `moto`, sans compte AWS.
- **Un test de bout en bout** démarre les quatre vrais services et rejoue le parcours complet : deux comptes, publication avec photo, abonnement, fil, désabonnement, changement de mot de passe.
- **Intégration continue** à chaque pull request : tests, construction des quatre images, démarrage de Docker Compose et validation du Terraform.

## 7. Déploiement sur AWS

`infra/` décrit l'infrastructure complète en Terraform : réseau sur deux zones, répartiteur de charge vers UI uniquement, quatre services ECS Fargate en sous-réseaux privés, découverte des services internes, trois tables DynamoDB, bucket S3, secrets et journaux CloudWatch. `infra/deploy.sh` envoie les images dans ECR puis déploie.

Le déploiement a été réalisé et testé sur un compte AWS Academy le 17 décembre 2026. Ce type de compte impose trois adaptations, prévues par des variables Terraform : le rôle `LabRole` à la place de rôles dédiés, un bucket créé à part, et un répartiteur de charge interne à la place de Cloud Map, interdit. Coût mesuré : environ 0,15 $ par heure, d'où une suppression de l'infrastructure entre deux démonstrations.

## 8. Organisation

| Membre | Partie |
| --- | --- |
| Abdallah Alex | UI, Users, sécurité |
| Falcao Felipe | Posts et photos |
| Caramella Enzo | Feed, conteneurs, infrastructure, intégration |

Chaque tâche passe par une branche et une pull request. Les contrats d'API, fixés dès le départ dans [architecture.md](architecture.md), ont permis de travailler en parallèle. Pendant l'intégration, Posts a été réécrit sur la structure commune, et les versions DynamoDB des trois services ainsi que le Terraform ont été ajoutés.

## 9. État et suites possibles

**Fait :** le parcours complet fonctionne en local et il est testé automatiquement. Il a aussi été vérifié sur AWS, avec les données dans DynamoDB et les photos dans S3.

**Pour une démonstration :** relancer `infra/deploy.sh` (environ 10 minutes), puis `terraform destroy` après la démonstration pour arrêter la facturation.

**Améliorations possibles :**

- Fil événementiel : Posts publie un événement dans SQS et Feed prépare les fils à l'avance.
- HTTPS avec un nom de domaine et un certificat ACM.
- Pagination du fil, commentaires et likes.
