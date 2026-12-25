resource "tailscale_dns_configuration" "this" {
  magic_dns          = true
  override_local_dns = true
  search_paths       = ["mrugesh.net"]

  nameservers {
    address            = var.dns_nameserver
    use_with_exit_node = false
  }

  split_dns {
    domain = "mrugesh.net"

    nameservers {
      address            = var.split_dns_nameserver
      use_with_exit_node = false
    }
  }

  split_dns {
    domain = "home.mrugesh.net"

    nameservers {
      address            = var.home_dns_nameserver
      use_with_exit_node = true
    }
  }

  lifecycle {
    prevent_destroy = true
  }
}
