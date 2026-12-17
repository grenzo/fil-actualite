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

- **105 tests automatiques** avec pytest : règles de chaque service, sécurité de l'interface et versions DynamoDB et S3 simulées avec `moto`, sans compte AWS.
- **Un test de bout en bout** démarre les quatre vrais services et rejoue le parcours complet : deux comptes, publication avec photo, abonnement, fil, désabonnement, changement de mot de passe.
- **Intégration continue** à chaque pull request : tests, construction des quatre images, démarrage de Docker Compose et validation du Terraform.

## 7. Déploiement sur AWS

`infra/` décrit l'infrastructure complète en Terraform : réseau sur deux zones, répartiteur de charge vers UI uniquement, quatre services ECS Fargate en sous-réseaux privés, découverte des services internes, trois tables DynamoDB, bucket S3, secrets et journaux CloudWatch. `infra/deploy.sh` envoie les images dans ECR puis déploie.

Le déploiement a été réalisé et testé sur un compte AWS Academy le 17 décembre 2026. Ce type de compte impose trois adaptations, prévues par des variables Terraform : le rôle `LabRole` à la place de rôles dédiés, un bucket créé à part, et un répartiteur de charge interne à la place de Cloud Map, interdit. Coût mesuré : environ 0,15 $ par heure, d'où une suppression de l'infrastructure entre deux démonstrations.

## 8. Visite guidée

Ces captures ont été prises le 17 décembre 2026 sur le site déployé sur AWS. Le site contenait alors 10 profils de démonstration et une quarantaine de publications. On suit Alice, une nouvelle utilisatrice.

### 8.1 Créer un compte et se connecter

Alice choisit un nom d'utilisateur, une adresse e-mail et un mot de passe d'au moins 12 caractères. UI transmet le formulaire à Users, qui vérifie que le nom et l'adresse sont libres puis enregistre le mot de passe haché.

![Inscription](images/01-inscription.png)

À la connexion, Users vérifie le mot de passe et renvoie un jeton JWT. UI le garde dans un cookie que le JavaScript de la page ne peut pas lire.

![Connexion](images/02-connexion.png)

Alice ne suit encore personne : son fil est vide et l'invite à explorer les profils.

![Fil vide](images/03-fil-vide.png)

### 8.2 Explorer : chercher un mot ou un profil

« Explorer » cherche à la fois dans les noms de profils (service Users) et dans le texte des publications (service Posts). Ici, le mot « calanques » ne correspond à aucun profil, mais à deux publications, avec leurs photos.

![Recherche d'un mot](images/04-recherche-mot.png)

La même barre de recherche trouve les profils par leur nom.

![Recherche d'un profil](images/05-recherche-profil.png)

### 8.3 Consulter un profil et s'abonner

Le profil affiche les publications de Sarah, les plus récentes d'abord, avec leurs photos. UI les demande à Posts, puis relaie chaque photo : le navigateur ne contacte jamais Posts directement.

![Profil](images/06-profil.png)

Après un clic sur « Suivre », Feed enregistre l'abonnement et le bouton devient « Ne plus suivre ».

![Abonnement](images/07-abonnement.png)

### 8.4 Le fil d'actualité

Alice suit maintenant 7 comptes. Feed récupère auprès de Posts les publications de ces comptes et les renvoie triées de la plus récente à la plus ancienne. UI y ajoute les noms des auteurs, demandés à Users.

![Fil d'actualité](images/08-fil.png)

Les photos s'affichent dans le fil. Elles sont stockées dans S3 et seul le service Posts peut les lire.

![Photos dans le fil](images/09-fil-photos.png)

### 8.5 Publier

Alice écrit un texte et joint une photo. Posts vérifie que le fichier est bien une image JPEG, PNG ou WebP de moins de 5 Mo avant de l'enregistrer.

![Nouvelle publication](images/10-publication.png)

La publication apparaît aussitôt sur son profil.

![Mon profil](images/11-mon-profil.png)

### 8.6 Abonnements, mot de passe, mobile

« Mes abonnements » liste les comptes suivis.

![Mes abonnements](images/12-abonnements.png)

Pour changer de mot de passe, il faut saisir l'ancien.

![Mot de passe](images/13-mot-de-passe.png)

L'interface s'adapte aux écrans de téléphone.

![Version mobile](images/14-mobile.png)

## 9. Organisation

| Membre | Partie |
| --- | --- |
| Abdallah Alex | UI, Users, sécurité |
| Falcao Felipe | Posts et photos |
| Caramella Enzo | Feed, conteneurs, infrastructure, intégration |

Chaque tâche passe par une branche et une pull request. Les contrats d'API, fixés dès le départ dans [architecture.md](architecture.md), ont permis de travailler en parallèle. Pendant l'intégration, Posts a été réécrit sur la structure commune, et les versions DynamoDB des trois services ainsi que le Terraform ont été ajoutés.

## 10. État et suites possibles

**Fait :** le parcours complet fonctionne en local et il est testé automatiquement. Il a aussi été vérifié sur AWS, avec les données dans DynamoDB et les photos dans S3.

**Pour une démonstration :** relancer `infra/deploy.sh` (environ 10 minutes), puis `terraform destroy` après la démonstration pour arrêter la facturation.

**Améliorations possibles :**

- Fil événementiel : Posts publie un événement dans SQS et Feed prépare les fils à l'avance.
- HTTPS avec un nom de domaine et un certificat ACM.
- Pagination du fil, commentaires et likes.
