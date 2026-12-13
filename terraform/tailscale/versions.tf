terraform {
  required_providers {
    tailscale = {
      source  = "tailscale/tailscale"
      version = "0.30.0"
    }
  }
  required_version = "~> 1.13"
}
