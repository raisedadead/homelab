resource "cloudflare_r2_bucket" "backups" {
  account_id = var.cloudflare_account_id
  name       = "homelab-backups"

  lifecycle {
    prevent_destroy = true
  }
}

resource "cloudflare_r2_bucket_lifecycle" "backups" {
  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.backups.name

  # workaround: cloudflare/terraform-provider-cloudflare#7506 keep the rules sorted by id
  rules = [
    {
      id         = "abort-multipart"
      enabled    = true
      conditions = { prefix = "" }
      abort_multipart_uploads_transition = {
        condition = { type = "Age", max_age = 86400 }
      }
    },
    {
      id         = "homebridge-daily-expire"
      enabled    = true
      conditions = { prefix = "homebridge/daily/" }
      delete_objects_transition = {
        condition = { type = "Age", max_age = 2592000 }
      }
    },
  ]
}

resource "cloudflare_account_token" "backups" {
  account_id = var.cloudflare_account_id
  name       = "homelab-backups"

  policies = [{
    effect = "allow"
    permission_groups = [
      for id in concat(local.permission_group_ids.r2_item_read, local.permission_group_ids.r2_item_write) : { id = id }
    ]
    resources = jsonencode({
      "com.cloudflare.edge.r2.bucket.${var.cloudflare_account_id}_default_${cloudflare_r2_bucket.backups.name}" = "*"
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

resource "onepassword_item" "backups" {
  vault    = data.onepassword_vault.cli.uuid
  title    = "Homelab-Backups-R2"
  category = "login"
  username = cloudflare_account_token.backups.id
  password = sha256(cloudflare_account_token.backups.value)

  section {
    label = "R2"

    field {
      label = "endpoint"
      type  = "STRING"
      value = local.r2_endpoint
    }

    field {
      label = "bucket"
      type  = "STRING"
      value = cloudflare_r2_bucket.backups.name
    }
  }
}
