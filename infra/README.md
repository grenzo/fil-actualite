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
| `ecs.tf` | Cluster Fargate, une définition de tâche et un service par composant, Cloud Map (`users.fil-actualite.internal`…), journaux CloudWatch |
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
| `image_tag` | commit courant | Fixé par `deploy.sh` |

Sans certificat, l'application est servie en HTTP sur le port 80 : suffisant pour une démonstration, pas pour de vrais comptes.

Pour mettre à jour le code, relancer `./deploy.sh` : les nouvelles images sont étiquetées avec le commit et ECS remplace les tâches progressivement, avec retour arrière automatique si elles ne démarrent pas.

## Coût et suppression

Le répartiteur de charge (environ 0,03 $/h) et la passerelle NAT (environ 0,05 $/h) sont facturés même sans trafic, en plus des quatre tâches Fargate. Supprimer tout après la démonstration :

```bash
terraform destroy
```

Les dépôts ECR, le bucket et les secrets sont configurés pour être supprimés avec leur contenu.
