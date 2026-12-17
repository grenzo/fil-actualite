# Infrastructure AWS

Terraform décrit tout le déploiement ; `deploy.sh` enchaîne la création des dépôts ECR, l'envoi des images et le déploiement.

```mermaid
flowchart LR
    N[Navigateur] -->|HTTP ou HTTPS| LB[Répartiteur de charge<br/>sous-réseaux publics]

    subgraph Privé[Sous-réseaux privés]
        UI --> U[Users]
        UI --> P[Posts]
        UI --> F[Feed]
        F --> P
    end

    LB --> UI
    U --> UD[(DynamoDB users)]
    P --> PD[(DynamoDB posts)]
    P --> S3[(S3 photos)]
    F --> FD[(DynamoDB feed)]
    Privé -.->|NAT| ECR[ECR, CloudWatch, Secrets Manager]
```

| Fichier | Contenu |
| --- | --- |
| `network.tf` | VPC sur deux zones, sous-réseaux publics et privés, une passerelle NAT, points de terminaison gratuits pour DynamoDB et S3 |
| `security_groups.tf` | Matrice de [securite.md](../docs/securite.md) : Internet → répartiteur → UI → Users, Posts, Feed ; Feed → Posts |
| `alb.tf` | Répartiteur de charge vers UI uniquement ; HTTPS si `certificate_arn` est fourni |
| `ecs.tf` | Cluster Fargate, une définition de tâche et un service par composant, journaux CloudWatch |
| `discovery.tf` | Découverte des services internes : Cloud Map (`users.fil-actualite.internal`), ou répartiteur interne avec un port par service quand Cloud Map est interdit |
| `data.tf` | Tables DynamoDB `users`, `posts` (index `by-id`) et `feed`, bucket S3 privé et chiffré |
| `secrets.tf` | Secrets JWT et UI générés en écriture seule : absents du code, du plan et de l'état |
| `iam.tf` | Par service, un rôle d'exécution et un rôle de tâche aux droits minimaux, issus de `security/` |
| `ecr.tf` | Un dépôt d'images par service, analyse à l'envoi, 10 images conservées |

## Déployer

Prérequis : Terraform 1.11 ou plus, AWS CLI configurée, Docker.

```bash
cd infra
./deploy.sh
```

| Variable | Défaut | Usage |
| --- | --- | --- |
| `region` | `eu-west-3` | Région AWS |
| `lab_role_arn` | vide | Avec AWS Academy, qui interdit de créer des rôles, ARN du `LabRole` à utiliser à la place |
| `certificate_arn` | vide | Certificat ACM : active HTTPS, la redirection du port 80 et `COOKIE_SECURE` |
| `desired_count` | `1` | Tâches par service |
| `service_discovery` | `cloudmap` | `alb` pour remplacer Cloud Map par un répartiteur interne (nécessaire avec AWS Academy) |
| `photos_bucket` | vide | Bucket S3 existant à utiliser au lieu d'en créer un (nécessaire avec AWS Academy) |
| `image_tag` | commit courant | Fixé par `deploy.sh` |

### Avec AWS Academy (Learner Lab)

Le Learner Lab impose la région `us-east-1`, interdit de créer des rôles IAM, interdit Cloud Map et empêche Terraform de lire certains réglages S3. Il faut donc créer le bucket à part, donner le `LabRole` et utiliser le répartiteur interne :

```bash
# Identifiants : « AWS Details » > « AWS CLI » à recopier dans ~/.aws/credentials
compte=$(aws sts get-caller-identity --query Account --output text)
aws s3 mb "s3://fil-actualite-photos-$compte" --region us-east-1
./deploy.sh -var region=us-east-1 \
  -var lab_role_arn="arn:aws:iam::$compte:role/LabRole" \
  -var photos_bucket="fil-actualite-photos-$compte" \
  -var service_discovery=alb
```

Cette configuration a été déployée et testée le 17 décembre 2026 : parcours complet sur le site public, publications dans DynamoDB, photo dans S3.

Les identifiants du lab expirent avec la session (4 heures) ; les ressources, elles, continuent d'être facturées sur le budget du lab. Garder le dossier `infra/` (il contient l'état Terraform `terraform.tfstate`) pour pouvoir tout supprimer plus tard avec les mêmes `-var`.

Sans certificat, l'application est servie en HTTP sur le port 80 : suffisant pour une démonstration, pas pour de vrais comptes.

Pour mettre à jour le code, relancer `./deploy.sh` : les nouvelles images sont étiquetées avec le commit et ECS remplace les tâches progressivement, avec retour arrière automatique si elles ne démarrent pas.

## Coût et suppression

Le répartiteur de charge (environ 0,03 $/h), le répartiteur interne en mode `alb` (autant) et la passerelle NAT (environ 0,05 $/h) sont facturés même sans trafic, en plus des quatre tâches Fargate (environ 0,05 $/h au total). Compter environ 0,15 $/h, soit 3,50 $ par jour : avec le budget de 50 $ d'AWS Academy, ne pas laisser tourner l'application entre deux démonstrations. Supprimer tout après la démonstration :

```bash
terraform destroy -var region=us-east-1 -var lab_role_arn=... -var photos_bucket=... -var service_discovery=alb
```

Les dépôts ECR, le bucket et les secrets sont configurés pour être supprimés avec leur contenu. Un bucket fourni par `photos_bucket` n'est pas géré par Terraform : le supprimer à part avec `aws s3 rb s3://<nom> --force`.
