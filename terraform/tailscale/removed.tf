removed {
  from = tailscale_acl.this

  lifecycle {
    destroy = false
  }
}
