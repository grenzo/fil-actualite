# Fil d'actualité

Projet de Cloud Computing, Polytech 2026-2027.

Application de type réseau social, découpée en microservices : un utilisateur crée un compte, publie des textes et des photos, suit d'autres utilisateurs et consulte leurs publications dans un fil.

> **État du projet :** Users, UI et Feed sont implémentés. L'inscription, la connexion, les mots de passe et les pages sont utilisables. Posts reste un squelette : une simulation séparée permet de vérifier le parcours publications/photos en attendant son implémentation.

## Lancer le projet

Il faut Docker et Docker Compose.

```bash
python tools/configure.py
docker compose up --build
```

L'application est sur <http://localhost:8000>, seul port exposé, lié à la boucle locale. `docker compose down` arrête les conteneurs en conservant les bases et les photos. Le générateur crée deux secrets différents dans `.env`, ignoré par Git, et préserve tout fichier existant. Si `.env` provient de l'ancien socle, ajouter aussi `UI_SECRET_KEY` avec une valeur aléatoire indépendante d'au moins 32 octets.

Chaque service écoute sur le port `5000` dans son conteneur et conserve `GET /health`. Users isole sa base dans `storage.py` ; UI n'a aucune base métier. `users/auth.py` est la source du contrat JWT commun aux quatre services. `python tools/sync_auth.py --check` vérifie les copies ; sans `--check`, la commande les synchronise.

### Essayer les publications avant la disponibilité de Posts

```bash
docker compose -f docker-compose.yml -f docker-compose.demo.yml up --build
```

Cette commande utilise les vrais services Users, UI et Feed, et le contrat Posts simulé dans `tests/fixtures/`. Créer deux comptes dans le navigateur, publier avec le second, puis le suivre avec le premier : la publication et sa photo apparaissent dans le fil. Les publications simulées sont en mémoire et disparaissent au redémarrage de Posts. Les comptes et les abonnements restent dans leurs volumes SQLite.

Quand l'API de Posts est disponible, arrêter cette composition et relancer **sans** `docker-compose.demo.yml`. UI utilise déjà les routes réelles et les formats décrits dans [architecture.md](docs/architecture.md) ; aucun mode fictif n'est intégré au code de l'interface.

### Tests

Avec Python 3.11 ou 3.12, depuis la racine :

```bash
python -m venv .venv
# Linux/macOS : source .venv/bin/activate
# PowerShell : .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python tools/sync_auth.py --check
python -m ruff check users ui tests tools --select E4,E7,E9,F
```

Les tests couvrent Users, la sécurité de UI, Feed et un parcours HTTP complet. Ce dernier démarre quatre processus isolés avec des bases temporaires et Posts simulé ; il n'utilise ni les comptes ni les volumes Docker locaux. Les tests de Feed existants restent exécutés.

### Configuration

| Variable | Usage |
| --- | --- |
| `JWT_SECRET` | Secret HS256 commun, au moins 32 octets aléatoires |
| `UI_SECRET_KEY` | Secret indépendant pour la session et le CSRF de UI |
| `USERS_URL`, `POSTS_URL`, `FEED_URL` | Adresses internes des API, jamais envoyées au navigateur |
| `SERVICE_TIMEOUT` | Délai de lecture HTTP de UI, 5 secondes par défaut |
| `COOKIE_SECURE` | `false` en HTTP local, `true` derrière HTTPS |
| `DB_PATH` | Fichier SQLite propre à Users ou Feed, configuré par Compose |

Le lancement ECS et les droits d'accès sont préparés dans [securite.md](docs/securite.md). Le passage au cloud attend la validation locale avec le vrai service Posts, conformément à l'organisation du projet.

## Première version

- Créer un compte, se connecter, se déconnecter et changer son mot de passe.
- Publier un texte, avec éventuellement une photo.
- Consulter les publications d'un utilisateur.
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
| Posts | Créer et consulter les publications | Textes, auteurs, dates, références des photos |
| Feed | Gérer les abonnements et construire le fil | Relations entre abonnés et comptes suivis |

Deux règles structurent le projet :

1. Le navigateur accède uniquement à UI.
2. Chaque microservice accède uniquement à ses propres données. Pour obtenir celles d'un autre service, il passe par son API.

## Stack prévue

| Besoin | En local | Sur AWS |
| --- | --- | --- |
| Services | Python, Flask | Conteneurs sur ECS |
| Démarrage | Docker Compose | Terraform |
| Données | SQLite, une base par service | DynamoDB |
| Photos | Stockage local | S3 |
| Fil | Appels HTTP entre services | Événements avec SQS ou EventBridge |

## Organisation du dépôt

```text
.
├── ui/          Application Flask, pages HTML et CSS
├── users/       API des comptes
├── posts/       API des publications
├── feed/        API des abonnements et du fil
├── infra/       Infrastructure Terraform (étape cloud)
├── docs/        Architecture et organisation
├── docker-compose.yml
└── .env.example Configuration d'exemple, sans véritable secret
```

## Documentation

- [Architecture détaillée](docs/architecture.md)
- [Organisation de l'équipe](docs/organisation.md)
- [Répartition des tâches](docs/taches.md)
- [Sécurité et préparation AWS](docs/securite.md)

## Équipe

| Membre | Responsabilité principale |
| --- | --- |
| Abdallah Alex | UI, Users, sécurité |
| Falcao Felipe | Posts, photos |
| Caramella Enzo | Feed, conteneurs, infrastructure, intégration |
