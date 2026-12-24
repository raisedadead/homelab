locals {
  permission_group_names = {
    r2_item_read  = "Workers R2 Storage Bucket Item Read"
    r2_item_write = "Workers R2 Storage Bucket Item Write"
    dns_read      = "DNS Read"
    dns_write     = "DNS Write"
    zone_read     = "Zone Read"
  }

  permission_group_ids = {
    for key, name in local.permission_group_names :
    key => [for group in data.cloudflare_account_api_token_permission_groups_list.this[key].result : group.id if group.name == name]
  }

  permission_groups_found = alltrue([for ids in values(local.permission_group_ids) : length(ids) == 1])

  r2_endpoint = "https://${var.cloudflare_account_id}.r2.cloudflarestorage.com"
}

data "cloudflare_account_api_token_permission_groups_list" "this" {
  for_each = local.permission_group_names

  account_id = var.cloudflare_account_id
  name       = replace(each.value, " ", "%20")
}

data "onepassword_vault" "cli" {
  name = "1P-CLI-AND-API"
}

resource "cloudflare_r2_bucket" "tfstate" {
  account_id = var.cloudflare_account_id
  name       = "homelab-tfstate"

  lifecycle {
    prevent_destroy = true
  }
}

resource "cloudflare_account_token" "tfstate" {
  account_id = var.cloudflare_account_id
  name       = "homelab-tofu-state"

  policies = [{
    effect = "allow"
    permission_groups = [
      for id in concat(local.permission_group_ids.r2_item_read, local.permission_group_ids.r2_item_write) : { id = id }
    ]
    resources = jsonencode({
      "com.cloudflare.edge.r2.bucket.${var.cloudflare_account_id}_default_${cloudflare_r2_bucket.tfstate.name}" = "*"
    })
  }]

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = local.permission_groups_found
      error_message = "Expected exactly one permission group for each name in local.permission_group_names."
    }
  }
}

resource "cloudflare_account_token" "dns" {
  account_id = var.cloudflare_account_id
  name       = "homelab-tofu-dns"

  policies = [{
    effect = "allow"
    permission_groups = [
      for id in concat(local.permission_group_ids.dns_read, local.permission_group_ids.dns_write, local.permission_group_ids.zone_read) : { id = id }
    ]
    resources = jsonencode({
      "com.cloudflare.api.account.zone.${var.cloudflare_zone_id_mrugesh_net}" = "*"
    })
  }]

  lifecycle {
    prevent_destroy = true

    precondition {
      condition     = local.permission_groups_found
      error_message = "Expected exactly one permission group for each name in local.permission_group_names."
    }
  }
}

resource "cloudflare_account_token" "acme_dns" {
  account_id = var.cloudflare_account_id
  name       = "homelab-acme-dns"

  policies = [{
    effect = "allow"
    permission_groups = [
      for id in concat(local.permission_group_ids.dns_write, local.permission_group_ids.zone_read) : { id = id }
    ]
    resources = jsonencode({
      "com.cloudflare.api.account.zone.${var.cloudflare_zone_id_mrugesh_net}" = "*"
    })
  }]

  lifecycle {
    precondition {
      condition     = local.permission_groups_found
      error_message = "Expected exactly one permission group for each name in local.permission_group_names."
    }
  }
}

resource "onepassword_item" "tfstate" {
  vault    = data.onepassword_vault.cli.uuid
  title    = "Homelab-Tofu-State-R2"
  category = "login"
  username = cloudflare_account_token.tfstate.id
  password = sha256(cloudflare_account_token.tfstate.value)

  section {
    label = "R2"

    field {
      label = "endpoint"
      type  = "STRING"
      value = local.r2_endpoint
    }
  }
}

resource "onepassword_item" "dns" {
  vault    = data.onepassword_vault.cli.uuid
  title    = "Homelab-Tofu-DNS-Token"
  category = "password"
  password = cloudflare_account_token.dns.value
}

resource "onepassword_item" "acme_dns" {
  vault    = data.onepassword_vault.cli.uuid
  title    = "Homelab-ACME-DNS-Token"
  category = "password"
  password = cloudflare_account_token.acme_dns.value
}
