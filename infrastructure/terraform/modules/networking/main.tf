# ============================================================
# Networking module — VPC, subnets, security groups
# Implement this module for your chosen cloud provider.
# ============================================================

variable "environment" {
  description = "Environment name (e.g. production)"
  type        = string
}

# Add provider-specific resources here:
# - VPC / Virtual Network
# - Public and private subnets
# - Internet gateway / NAT gateway
# - Security groups / NSGs
# - DNS / Route 53 hosted zones

output "vpc_id" {
  description = "ID of the created VPC"
  value       = "" # replace with actual resource reference
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = [] # replace with actual resource reference
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = [] # replace with actual resource reference
}
