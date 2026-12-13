data "cloudflare_dns_records" "live" {
  zone_id = var.cloudflare_zone_id_mrugesh_net
}

locals {
  zone_id = nonsensitive(var.cloudflare_zone_id_mrugesh_net)
  live    = data.cloudflare_dns_records.live.result

  record_ids = {
    root-a                = try(coalesce(one([for r in local.live : r.id if r.type == "A" && r.name == "mrugesh.net"])), "none")
    www-cname-mrugesh-net = try(coalesce(one([for r in local.live : r.id if r.type == "CNAME" && r.name == "www.mrugesh.net"])), "none")
    dmarc-txt             = try(coalesce(one([for r in local.live : r.id if r.type == "TXT" && r.name == "_dmarc.mrugesh.net"])), "none")
    spf-txt               = try(coalesce(one([for r in local.live : r.id if r.type == "TXT" && r.name == "mrugesh.net" && strcontains(r.content, "v=spf1")])), "none")
    home-A-record         = try(coalesce(one([for r in local.live : r.id if r.type == "A" && r.name == "home.mrugesh.net"])), "none")
  }
}

import {
  to = cloudflare_zone.mrugesh-net
  id = local.zone_id
}

import {
  to = cloudflare_dns_record.root-a
  id = "${local.zone_id}/${local.record_ids.root-a}"
}

import {
  to = cloudflare_dns_record.www-cname-mrugesh-net
  id = "${local.zone_id}/${local.record_ids.www-cname-mrugesh-net}"
}

import {
  to = cloudflare_dns_record.dmarc-txt
  id = "${local.zone_id}/${local.record_ids.dmarc-txt}"
}

import {
  to = cloudflare_dns_record.spf-txt
  id = "${local.zone_id}/${local.record_ids.spf-txt}"
}

import {
  to = cloudflare_dns_record.home-A-record
  id = "${local.zone_id}/${local.record_ids.home-A-record}"
}
