variable "cloudflare_api_token" {
  description = "Root Cloudflare token (CF-Account-Token-Homelab in 1Password). Used only for bootstrap runs."
  type        = string
  sensitive   = true
}

variable "cloudflare_account_id" {
  description = "Cloudflare account ID (Cloudflare-Homelab-Account in 1Password)."
  type        = string
  sensitive   = true
}

variable "cloudflare_zone_id_mrugesh_net" {
  description = "Zone ID of mrugesh.net (Cloudflare-Homelab-Account in 1Password)."
  type        = string
  sensitive   = true
}

variable "state_passphrase" {
  description = "State and plan passphrase (Homelab-Tofu-State-Passphrase in 1Password)."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.state_passphrase) >= 32
    error_message = "state_passphrase must have 32 characters or more. Run tofu in the stack folder, where direnv loads op.refs (docs/runbooks/opentofu.md)."
  }
}
