resource "tailscale_acl" "this" {
  acl = templatefile("${path.module}/policy.hujson.tftpl", {})
}
