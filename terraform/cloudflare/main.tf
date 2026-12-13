provider "cloudflare" {
  api_token = var.cloudflare_api_token
}

resource "cloudflare_zone" "mrugesh-net" {
  name = "mrugesh.net"
  type = "full"
  account = {
    id = var.cloudflare_account_id
  }

  lifecycle {
    prevent_destroy = true
  }
}
