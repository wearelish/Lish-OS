# ============================================================
# Compute module — container/VM resources
# Implement this module for your chosen cloud provider.
# ============================================================

variable "environment" {
  description = "Environment name"
  type        = string
}

variable "vpc_id" {
  description = "VPC ID to deploy into"
  type        = string
}

variable "subnet_ids" {
  description = "Subnet IDs for compute resources"
  type        = list(string)
}

# Add provider-specific resources here:
# - ECS / Cloud Run / Azure Container Apps
# - RDS / Cloud SQL / Azure Database for PostgreSQL
# - ElastiCache / Memorystore / Azure Cache for Redis
# - Load balancer / Application Gateway
# - Auto-scaling groups / policies

output "load_balancer_dns" {
  description = "Public DNS of the load balancer"
  value       = "" # replace with actual resource reference
}
