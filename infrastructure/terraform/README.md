# Infrastructure — Terraform

This directory contains Terraform configuration for provisioning Lish OS cloud infrastructure.

> The Terraform configs here are **scaffolding only** — no cloud provider is configured yet. Fill in the module implementations and backend config when you are ready to deploy to a cloud provider.

## Structure

```
terraform/
├── environments/
│   └── production/        # Production environment root module
│       ├── main.tf
│       ├── variables.tf
│       └── outputs.tf
└── modules/
    ├── networking/        # VPC, subnets, security groups
    └── compute/           # Container / VM compute resources
```

## Usage

```bash
cd infrastructure/terraform/environments/production

# Initialise providers and backend
terraform init

# Preview changes
terraform plan -var-file="production.tfvars"

# Apply
terraform apply -var-file="production.tfvars"
```

## Adding a Cloud Provider

1. Edit `environments/production/main.tf` and add your provider block.
2. Configure a remote backend (S3, GCS, Azure Blob) in `environments/production/main.tf`.
3. Implement the `networking` and `compute` modules.
4. Run `terraform init` to download providers.
