# ============================================================
# Lish OS — Production environment
# ============================================================
# TODO: Configure your cloud provider and remote state backend.
#
# Example (AWS):
#
# terraform {
#   required_version = ">= 1.9"
#
#   required_providers {
#     aws = {
#       source  = "hashicorp/aws"
#       version = "~> 5.0"
#     }
#   }
#
#   backend "s3" {
#     bucket         = "lishos-terraform-state"
#     key            = "production/terraform.tfstate"
#     region         = "us-east-1"
#     encrypt        = true
#     dynamodb_table = "lishos-terraform-locks"
#   }
# }
#
# provider "aws" {
#   region = var.aws_region
# }
#
# module "networking" {
#   source      = "../../modules/networking"
#   environment = var.environment
#   vpc_cidr    = var.vpc_cidr
# }
#
# module "compute" {
#   source         = "../../modules/compute"
#   environment    = var.environment
#   vpc_id         = module.networking.vpc_id
#   subnet_ids     = module.networking.private_subnet_ids
# }
# ============================================================
