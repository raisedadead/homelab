terraform {
  required_providers {
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "5.30.0"
    }
    onepassword = {
      source  = "1password/onepassword"
      version = "3.5.0"
    }
  }
  required_version = "~> 1.13"
}
