# Architecture

Ce document décrit l'architecture visée. Il reste une proposition de départ : les API et les modèles peuvent évoluer, à condition de mettre ce document à jour dans la même pull request.

## Principes

- **UI est le seul point d'entrée.** Le navigateur ne contacte jamais directement Users, Posts ou Feed.
- **Chaque service possède ses données.** Aucun service ne lit la base d'un autre.
- **Les identifiants circulent, pas les jointures.** `author_id` ou `followed_id` sont de simples valeurs, sans clé étrangère entre services.
- **Le stockage est isolé.** Dans chaque service, un fichier dédié regroupe les accès aux données pour faciliter le passage de SQLite à DynamoDB.
- **Aucun secret dans Git.** La configuration passe par des variables d'environnement.

## Version locale

Tous les services tournent dans des conteneurs lancés par Docker Compose et communiquent sur le réseau interne. Seul le port de UI est exposé sur la machine.

Le fil est calculé à chaque consultation :

```mermaid
sequenceDiagram
    actor N as Navigateur
    participant UI
    participant F as Feed
    participant P as Posts
    participant U as Users

    N->>UI: GET /
    UI->>F: GET /feed avec le JWT
    F->>F: Lit les comptes suivis
    F->>P: GET /posts?authors=2,5,9
    P-->>F: Publications triées par date
    F-->>UI: Fil
    UI->>U: GET /users?ids=2,5,9
    U-->>UI: Noms d'utilisateur
    UI-->>N: Page d'accueil
```

## Authentification

1. UI transmet l'identifiant et le mot de passe à Users.
2. Users vérifie le mot de passe haché et renvoie un JWT signé.
3. UI conserve le JWT dans un cookie `HttpOnly`.
4. UI ajoute le JWT dans l'en-tête `Authorization` de ses appels aux services.
5. Chaque service vérifie la signature et lit l'identifiant de l'utilisateur dans le jeton.

La déconnexion supprime le cookie. Le jeton a une durée de vie courte, car il n'est pas révoqué côté serveur.

## Contrats d'API

Ces contrats permettent de travailler en parallèle. Sauf mention contraire, les routes demandent un JWT valide.

### Users

| Méthode | Route | Rôle |
| --- | --- | --- |
| `POST` | `/register` | Créer un compte (public) |
| `POST` | `/login` | Se connecter et obtenir un JWT (public) |
| `PUT` | `/me/password` | Changer son mot de passe |
| `GET` | `/users/{id}` | Consulter un profil |
| `GET` | `/users?ids=1,2` | Récupérer plusieurs profils |
| `GET` | `/users?search=nom` | Rechercher un utilisateur |

Corps et réponses de Users :

- `POST /register` reçoit `{"username": "alex", "email": "alex@example.test", "password": "..."}` et renvoie `201` avec `{"user": {"id": 1, "username": "alex", "created_at": "..."}}`. Un nom ou un e-mail déjà pris renvoie `409`, sans distinction de casse.
- Le nom contient 3 à 32 lettres, chiffres, points, tirets ou underscores. Le mot de passe contient 12 à 128 caractères ; il est haché avec scrypt. Les champs invalides renvoient `400`.
- `POST /login` reçoit `{"username": "alex", "password": "..."}` ; le champ `username` accepte également l'e-mail. La réponse contient `token`, `token_type: "Bearer"`, `expires_in: 3600` et `user`. Un échec renvoie `401` avec le même message pour un compte inconnu ou un mot de passe incorrect.
- `PUT /me/password` reçoit `{"old_password": "...", "new_password": "..."}` et renvoie `204`. L'ancien mot de passe est obligatoire. Les jetons déjà émis expirent normalement au bout d'une heure ; ce changement ne les révoque pas.
- Un profil est enveloppé dans `{"user": {...}}`, une liste dans `{"users": [...]}`. Seuls `id`, `username` et `created_at` sont publics, jamais l'e-mail ou le hachage du mot de passe.
- `ids` accepte de 1 à 100 identifiants positifs. `search` contient 1 à 64 caractères et renvoie au plus 50 profils. Les caractères `%` et `_` sont recherchés littéralement.

Le JWT utilise HS256 et `JWT_SECRET` (au moins 32 octets aléatoires). `sub` est un identifiant décimal **sous forme de chaîne**, `username` est le nom du compte, `iat` la date d'émission et `exp` l'expiration après une heure. Tous les services utilisent le même `auth.py`. La source est `users/auth.py` ; `python tools/sync_auth.py` distribue ses copies et `--check` vérifie leur conformité. Le décorateur `require_auth` expose `g.user_id`, `g.username` et `g.token`.

### Posts

| Méthode | Route | Rôle |
| --- | --- | --- |
| `POST` | `/posts` | Créer une publication, avec une photo facultative |
| `GET` | `/posts/{id}/image` | Récupérer la photo d'une publication |
| `GET` | `/posts?authors=1,2&limit=50` | Lister les publications d'un ou plusieurs auteurs, de la plus récente à la plus ancienne |
| `GET` | `/posts/search?q=mot&limit=20` | Chercher un mot dans le texte des publications, sans tenir compte de la casse |

`GET /posts` renvoie `{"posts": [...]}`. Chaque publication contient au moins `id`, `author_id`, `content`, `has_image` et `created_at` (ISO 8601 en UTC). Feed s'appuie sur ce format.

`POST /posts` reçoit un formulaire `multipart/form-data` : champ `content` (1 à 5 000 caractères après suppression des espaces de bord) et fichier `photo` facultatif (JPEG, PNG ou WebP, au plus 5 Mo et 25 mégapixels). La réponse est `201` avec `{"post": {...}}` et l'en-tête `Location`. L'auteur provient exclusivement du JWT. Posts reconnaît le format à la signature du fichier, puis le décode entièrement avec Pillow : un fichier corrompu ou déguisé est refusé avec `400`, sans rien stocker. La photo est enregistrée sous un nom UUID. `GET /posts/{id}/image` renvoie ses octets avec le type MIME de l'image, ou `404` sans photo.

`GET /posts` exige `authors` (1 à 100 identifiants positifs) ; `limit` va de 1 à 100, 50 par défaut. Toute autre valeur renvoie `400`.

`GET /posts/search` exige `q` (1 à 64 caractères) et renvoie au plus `limit` publications (20 par défaut), les plus récentes d'abord, au même format. La comparaison ignore la casse, accents compris. Sur DynamoDB, la recherche parcourt la table (`Scan`) et s'arrête dès que la limite est atteinte.

### Feed

| Méthode | Route | Rôle |
| --- | --- | --- |
| `PUT` | `/follows/{user_id}` | Suivre un utilisateur |
| `DELETE` | `/follows/{user_id}` | Ne plus suivre un utilisateur |
| `GET` | `/follows` | Lister ses abonnements |
| `GET` | `/feed` | Obtenir son fil |

Réponses de Feed :

- `PUT` et `DELETE /follows/{user_id}` renvoient `204`. Suivre deux fois le même compte ne change rien ; se suivre soi-même renvoie `400`.
- `GET /follows` renvoie `{"follows": [2, 5, 9]}`, la liste des identifiants suivis.
- `GET /feed?limit=50` renvoie `{"posts": [...]}` au format de Posts, du plus récent au plus ancien, ou `503` si Posts ne répond pas dans les 3 secondes. `limit` va de 1 à 100.
- Un compte suit au plus 100 comptes, la limite d'auteurs de `GET /posts` ; au-delà, `PUT /follows/{user_id}` renvoie `400`.

Tous les services exposent aussi `GET /health`, sans authentification, pour les vérifications de santé.

### UI

UI ne conserve aucune donnée métier et n'ouvre aucune base. Ses pages sont rendues côté serveur avec Jinja ; le navigateur n'appelle que UI.

| Route navigateur | Usage | Appels internes |
| --- | --- | --- |
| `GET/POST /register` | Inscription | Users `/register` |
| `GET/POST /login` | Connexion | Users `/login` |
| `POST /logout` | Suppression du cookie JWT | Aucun |
| `GET/POST /account/password` | Mot de passe | Users `/me/password` |
| `GET /` | Fil avec noms d'auteurs | Feed `/feed`, Users `/users?ids=...` |
| `GET /profiles/{id}` | Profil, publications et abonnement | Users, Posts et Feed |
| `GET /search?q=...` | Recherche de profils et de publications | Users `/users?search=...`, Posts `/posts/search?q=...` |
| `GET /following` | Comptes suivis | Feed `/follows`, Users `/users?ids=...` |
| `POST /profiles/{id}/follow` ou `/unfollow` | Ajouter ou retirer un abonnement | Feed `PUT/DELETE /follows/{id}` |
| `GET/POST /publish` | Publication et photo facultative | Posts `/posts` |
| `GET /posts/{id}/image` | Relais de photo authentifié | Posts `/posts/{id}/image` |

Le JWT n'apparaît ni dans le HTML ni dans les URL. Il reste dans le cookie `access_token`, `HttpOnly`, `SameSite=Lax`, et est transmis explicitement par UI en en-tête `Authorization: Bearer ...`. Un second secret indépendant, `UI_SECRET_KEY`, signe la session des messages et de la protection CSRF. Tous les formulaires POST, y compris connexion et déconnexion, sont protégés. En HTTPS, `COOKIE_SECURE=true` active les cookies `Secure` et HSTS.

Chaque appel HTTP a un délai de connexion de 2 secondes et un délai de lecture de `SERVICE_TIMEOUT` (5 secondes par défaut, supérieur aux 3 secondes de Feed). Les redirections des services ne sont pas suivies. Une panne ou une réponse invalide produit une page explicite avec le statut `503`. Le relais photo n'accepte que les trois types d'images prévus et arrête la lecture au-delà de 5 Mio. Les textes sont échappés automatiquement par Jinja.

## Modèle de données

```text
Users.users     id, username, email, password_hash, created_at
Posts.posts     id, author_id, content, image_key, created_at
Feed.follows    follower_id, followed_id, created_at
```

Chaque `storage.py` propose deux classes de même interface : SQLite en local, DynamoDB sur AWS. La variable `USERS_TABLE`, `POSTS_TABLE` ou `FEED_TABLE` choisit DynamoDB ; de même, `PHOTOS_BUCKET` fait passer `posts/images.py` du dossier local à S3.

| Table | Clés | Accès |
| --- | --- | --- |
| Users | `pk` seule : `user#<id>`, `username#<nom>`, `email#<adresse>`, `counter` | Création en transaction : le profil et les réservations du nom et de l'e-mail sont écrits ensemble ou pas du tout, ce qui garantit l'unicité. Identifiants issus d'un compteur atomique. Recherche par `Scan` filtré, borné à 50 résultats |
| Posts | Partition `author_id`, tri `created_at` ; index `by-id` sur `id` | Une requête par auteur, triée par date, puis fusion ; l'index sert à retrouver la photo d'une publication. Identifiant numérique : millisecondes depuis 2020 suivies de 20 bits aléatoires |
| Feed | Partition `follower_id`, tri `followed_id` | Une requête lit tous les abonnements d'un compte ; la clé composée rend « suivre » idempotent |

Les photos sont stockées dans un bucket S3 privé, sous le préfixe `photos/`. Seul Posts y accède ; UI relaie les octets au navigateur.

## Version AWS

Le passage au cloud commence lorsque le parcours local fonctionne de bout en bout. L'ordre suit les paliers du cours : données dans les services AWS, déploiement sur ECS avec Terraform, puis sécurisation.

```mermaid
flowchart LR
    B[Navigateur] --> LB[Répartiteur de charge]

    subgraph ECS
        UI[UI]
        U[Users]
        P[Posts]
        F[Feed]
    end

    LB --> UI
    UI --> U
    UI --> P
    UI --> F
    F --> P
    U --> UD[(DynamoDB Users)]
    P --> PD[(DynamoDB Posts)]
    F --> FD[(DynamoDB Feed)]
    P --> S3[(S3 Photos)]
    P -. publication créée .-> Q[SQS ou EventBridge]
    Q -.-> F
```

Cette architecture est décrite dans `infra/` (voir [infra/README.md](../infra/README.md)). Les appels internes passent par la découverte de services Cloud Map (`http://posts.fil-actualite.internal:5000`, etc.) ou, sur AWS Academy qui interdit Cloud Map, par un répartiteur de charge interne avec un port par service. La version événementielle avec SQS reste optionnelle.

## Évolution du fil

| Étape | Fonctionnement | Intérêt |
| --- | --- | --- |
| Première version | Feed appelle Posts à chaque consultation | Simple à réaliser et à tester |
| Version événementielle | Posts publie un événement, Feed prépare les fils à l'avance | Réduit le couplage et les appels à la lecture |

## Risques identifiés

| Risque | Réponse prévue |
| --- | --- |
| Une API change sans prévenir | Tout changement de contrat passe par une pull request relue par le service concerné |
| Feed dépend de Posts | Feed renvoie une erreur claire si Posts ne répond pas, et un délai d'expiration limite l'attente |
| Le fil devient lent avec beaucoup d'abonnements | Limitation avec `limit`, puis version événementielle |
| Un secret est publié | `.env` ignoré par Git, seul `.env.example` est versionné |
