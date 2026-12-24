resource "cloudflare_dns_record" "root-a" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
  name    = "mrugesh.net"
  type    = "A"
  content = "192.0.2.1"
  proxied = true
  ttl     = 1
}

resource "cloudflare_dns_record" "www-cname-mrugesh-net" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
  name    = "www.mrugesh.net"
  type    = "CNAME"
  content = "mrugesh.net"
  proxied = true
  ttl     = 1
}

resource "cloudflare_dns_record" "dmarc-txt" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
  name    = "_dmarc.mrugesh.net"
  type    = "TXT"
  content = "v=DMARC1; p=reject; rua=mailto:noreply@mrugesh.net"
  proxied = false
  ttl     = 1
}

resource "cloudflare_dns_record" "spf-txt" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
  name    = "mrugesh.net"
  type    = "TXT"
  content = "v=spf1 -all"
  proxied = false
  ttl     = 1
}

resource "cloudflare_dns_record" "home-A-record" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
  name    = "home.mrugesh.net"
  type    = "A"
  content = "192.168.1.200"
  proxied = false
  ttl     = 1
}

resource "cloudflare_dns_record" "home-services-A-record" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
  name    = "*.home.mrugesh.net"
  type    = "A"
  content = cloudflare_dns_record.home-A-record.content
  proxied = false
  ttl     = 1
}
