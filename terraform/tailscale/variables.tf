variable "state_passphrase" {
  description = "State and plan passphrase (Homelab-Tofu-State-Passphrase in 1Password)."
  type        = string
  sensitive   = true

  validation {
    condition     = length(var.state_passphrase) >= 32
    error_message = "state_passphrase must have 32 characters or more. Run tofu in the stack folder, where direnv loads op.refs (docs/runbooks/opentofu.md)."
  }
}

variable "dns_nameserver" {
  description = "Global nameserver of the tailnet (dns_nameserver in Homelab-Tailscale-OAuth)."
  type        = string
}

variable "split_dns_nameserver" {
  description = "Nameserver for the mrugesh.net split DNS (split_dns_nameserver in Homelab-Tailscale-OAuth)."
  type        = string
}

variable "home_dns_nameserver" {
  description = "Nameserver for the home.mrugesh.net split DNS (home_dns_nameserver in Homelab-Tailscale-OAuth)."
  type        = string
}
