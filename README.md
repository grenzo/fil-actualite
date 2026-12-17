# Fil d'actualité

Projet de Cloud Computing, Polytech 2026-2027.

Application de type réseau social, découpée en microservices : un utilisateur crée un compte, publie des textes et des photos, suit d'autres utilisateurs et consulte leurs publications dans un fil.

> **État du projet :** la première version est terminée. Elle fonctionne de bout en bout en local avec les quatre vrais services : comptes, publications avec photo, recherche de profils et de mots, abonnements, fil. Chaque service sait aussi utiliser DynamoDB et S3. `infra/` décrit le déploiement complet sur AWS (ECS Fargate, répartiteurs de charge, DynamoDB, S3, Secrets Manager). Il a été déployé et testé sur un compte AWS Academy, avec 10 profils et une quarantaine de publications de démonstration.

<p align="center">
  <img src="docs/images/09-fil-photos.png" alt="Fil d'actualité avec photos" width="49%">
  <img src="docs/images/04-recherche-mot.png" alt="Recherche d'un mot dans Explorer" width="24%">
  <img src="docs/images/14-mobile.png" alt="Version mobile" width="20%">
</p>

La [visite guidée du rapport](docs/rapport.md#8-visite-guidée) présente le parcours complet en 14 captures prises sur le site déployé.

| Partie | Contenu | État |
| --- | --- | --- |
| UI, Users, sécurité (Alex) | Pages, comptes, JWT, CSRF, cookies, relais des photos, page « Explorer » | Fait, testé ; adaptateur DynamoDB de Users ajouté |
| Posts, photos (Felipe) | Publications, recherche dans le texte, validation réelle des images, stockage local ou S3 | Fait, testé, réécrit sur la structure commune |
| Feed, infrastructure, intégration (Enzo) | Abonnements, fil, Compose, Terraform, CI | Fait, testé ; déployé et testé sur AWS Academy |

## Lancer le projet

Il faut Docker et Docker Compose, et Python 3.11 ou 3.12 pour générer la configuration. Depuis la racine du dépôt :

```bash
python tools/configure.py
docker compose up --build
```

L'application est sur <http://localhost:8000>, seul port exposé, lié à la boucle locale. `docker compose down` arrête les conteneurs en conservant les bases et les photos ; ajouter `-v` efface aussi les volumes. Le générateur crée deux secrets différents dans `.env`, ignoré par Git, et préserve tout fichier existant. Si `.env` provient de l'ancien socle, ajouter `UI_SECRET_KEY` avec une valeur aléatoire indépendante d'au moins 32 octets.

Chaque service est un paquet Python (`app.py` avec `create_app()`, `storage.py`, `auth.py`), servi par Gunicorn (2 processus de 4 threads), écoute sur le port `5000` dans son conteneur, tourne sans root et expose `GET /health`. `users/auth.py` est la source du contrat JWT commun ; `python tools/sync_auth.py --check` vérifie ses copies, sans `--check` la commande les synchronise.

### Vérification manuelle

1. Sur <http://localhost:8000/register>, créer un compte A (mot de passe de 12 à 128 caractères), puis se connecter : le fil authentifié apparaît.
2. Dans « Mot de passe », vérifier qu'un ancien mot de passe incorrect est refusé, puis changer le mot de passe. Après déconnexion, seul le nouveau fonctionne.
3. Se déconnecter, créer un compte B et publier un texte avec une photo JPEG, PNG ou WebP de moins de 5 Mo, puis un second texte. Les deux apparaissent sur le profil de B, avec la photo.
4. Revenir sur A, rechercher B dans « Explorer » et cliquer sur « Suivre ». B apparaît dans « Mes abonnements ». Chercher un mot d'une publication de B dans « Explorer » : elle apparaît sous « Publications ».
5. Dans « Mon fil », les deux textes de B apparaissent du plus récent au plus ancien, avec la photo.
6. « Ne plus suivre » B : ses publications disparaissent du fil de A.
7. Après déconnexion, <http://localhost:8000/> redirige vers la connexion.

### Tests

```bash
python -m venv .venv
# Linux/macOS : source .venv/bin/activate
# PowerShell : .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python tools/sync_auth.py --check
```

Les 105 tests couvrent les quatre services avec des bases temporaires, les variantes DynamoDB et S3 (simulées avec `moto`, sans compte AWS) et un parcours HTTP complet : quatre vrais services démarrés dans des processus séparés, deux comptes, publications avec photo, recherche de profil et de mot, abonnement, fil, désabonnement, changement de mot de passe. La CI GitHub Actions lance ces tests, construit les quatre images, démarre la composition et valide le Terraform à chaque pull request.

### Configuration

| Variable | Service | Usage |
| --- | --- | --- |
| `JWT_SECRET` | Tous | Secret HS256 commun, au moins 32 octets aléatoires |
| `UI_SECRET_KEY` | UI | Secret indépendant pour la session et le CSRF |
| `USERS_URL`, `POSTS_URL`, `FEED_URL` | UI, Feed | Adresses internes des API, jamais envoyées au navigateur |
| `SERVICE_TIMEOUT` | UI | Délai de lecture HTTP, 5 secondes par défaut |
| `COOKIE_SECURE` | UI | `false` en HTTP local, `true` derrière HTTPS |
| `DB_PATH` | Users, Posts, Feed | Fichier SQLite, configuré par Compose |
| `PHOTOS_DIR` | Posts | Dossier des photos, monté en volume |
| `USERS_TABLE`, `POSTS_TABLE`, `FEED_TABLE` | Users, Posts, Feed | Si définie, le service utilise cette table DynamoDB au lieu de SQLite |
| `PHOTOS_BUCKET` | Posts | Si définie, les photos vont dans ce bucket S3 au lieu de `PHOTOS_DIR` |

## Déploiement sur AWS

Il faut Terraform 1.11 ou plus, l'AWS CLI configurée et Docker. Le script crée les dépôts ECR, y pousse les quatre images puis déploie le reste :

```bash
cd infra
./deploy.sh                                              # compte AWS classique
```

Sur AWS Academy, le rôle `LabRole` remplace les rôles créés par Terraform, le bucket des photos doit exister avant le déploiement et Cloud Map est interdit : on passe par un répartiteur interne.

```bash
./deploy.sh -var region=us-east-1 \
  -var lab_role_arn=arn:aws:iam::<compte>:role/LabRole \
  -var photos_bucket=<bucket-existant> \
  -var service_discovery=alb
```

L'adresse de l'application s'affiche à la fin. Le détail (ressources, coûts, HTTPS, suppression) est dans [infra/README.md](infra/README.md). Penser à `terraform destroy`, avec les mêmes `-var`, après la démonstration : le répartiteur de charge et la passerelle NAT sont facturés à l'heure (environ 0,15 $/h pour l'ensemble).

## Fonctionnalités

- Créer un compte, se connecter, se déconnecter et changer son mot de passe.
- Publier un texte, avec éventuellement une photo.
- Consulter les publications d'un utilisateur.
- Dans « Explorer », chercher des profils par leur nom et des mots dans le texte des publications, sans tenir compte des majuscules, y compris accentuées (« DEUXIÈME » trouve « deuxième »).
- Suivre et ne plus suivre un utilisateur.
- Afficher les publications des comptes suivis, de la plus récente à la plus ancienne.

Les commentaires, les likes et la messagerie sont hors périmètre tant que ce parcours n'est pas terminé.

## Architecture

```mermaid
flowchart LR
    B[Navigateur] --> UI[UI]
    UI --> U[Users]
    UI --> P[Posts]
    UI --> F[Feed]
    F -->|API Posts| P
    U --> UD[(Données Users)]
    P --> PD[(Données Posts)]
    F --> FD[(Données Feed)]
```

| Composant | Responsabilité | Données propres |
| --- | --- | --- |
| UI | Afficher les pages et transmettre les actions aux microservices | Aucune donnée métier |
| Users | Gérer les comptes et l'authentification | Identifiants, profils, mots de passe hachés |
| Posts | Créer, consulter et rechercher les publications | Textes, auteurs, dates, références des photos |
| Feed | Gérer les abonnements et construire le fil | Relations entre abonnés et comptes suivis |

Deux règles structurent le projet :

1. Le navigateur accède uniquement à UI.
2. Chaque microservice accède uniquement à ses propres données. Pour obtenir celles d'un autre service, il passe par son API.

## Stack

| Besoin | En local | Sur AWS |
| --- | --- | --- |
| Services | Python, Flask, Gunicorn | Conteneurs sur ECS Fargate |
| Démarrage | Docker Compose | Terraform |
| Données | SQLite, une base par service | DynamoDB |
| Photos | Stockage local | S3 |
| Secrets | Fichier `.env` | Secrets Manager |
| Fil | Appels HTTP entre services | Appels HTTP via Cloud Map ou un répartiteur interne (événements SQS en option) |

## Organisation du dépôt

```text
.
├── ui/          Application Flask, pages HTML et CSS
├── users/       API des comptes
├── posts/       API des publications
├── feed/        API des abonnements et du fil
├── infra/       Infrastructure Terraform et script de déploiement
├── tests/       Tests de chaque service et parcours de bout en bout
├── tools/       Génération de .env et synchronisation de auth.py
├── docs/        Architecture, organisation, rapport et captures (images/)
├── .github/     Intégration continue
├── docker-compose.yml
└── .env.example Configuration d'exemple, sans véritable secret
```

## Documentation

- [Architecture détaillée](docs/architecture.md)
- [Organisation de l'équipe](docs/organisation.md)
- [Répartition des tâches](docs/taches.md)
- [Sécurité et AWS](docs/securite.md)
- [Rapport de projet et visite guidée](docs/rapport.md)

## Équipe

| Membre | Responsabilité principale |
| --- | --- |
| Abdallah Alex | UI, Users, sécurité |
| Falcao Felipe | Posts, photos |
| Caramella Enzo | Feed, conteneurs, infrastructure, intégration |
