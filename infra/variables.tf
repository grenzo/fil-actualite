variable "region" {
  description = "Région AWS du déploiement."
  type        = string
  default     = "eu-west-3"
}

variable "project" {
  description = "Préfixe des noms de ressources."
  type        = string
  default     = "fil-actualite"
}

variable "image_tag" {
  description = "Étiquette des images poussées dans ECR (deploy.sh utilise le commit courant)."
  type        = string
  default     = "latest"
}

variable "certificate_arn" {
  description = "Certificat ACM pour HTTPS. Vide : le répartiteur écoute en HTTP sur le port 80 (démonstration uniquement)."
  type        = string
  default     = ""
}

variable "lab_role_arn" {
  description = "Rôle imposé par AWS Academy (LabRole). Vide : Terraform crée un rôle d'exécution et un rôle de tâche par service."
  type        = string
  default     = ""
}

variable "desired_count" {
  description = "Nombre de tâches par service."
  type        = number
  default     = 1
}

variable "photos_bucket" {
  description = "Bucket S3 existant pour les photos. Vide : Terraform le crée. À renseigner avec AWS Academy (voir README)."
  type        = string
  default     = ""
}

variable "service_discovery" {
  description = "Découverte des services internes : cloudmap (noms DNS privés) ou alb (répartiteur interne, quand Cloud Map est interdit, comme dans AWS Academy)."
  type        = string
  default     = "cloudmap"

  validation {
    condition     = contains(["cloudmap", "alb"], var.service_discovery)
    error_message = "service_discovery vaut cloudmap ou alb."
  }
}
