# OpenTofu

**Audience:** operator. **Trigger:** you change the Cloudflare DNS or the tailnet policy, or you make the R2 state bucket for the first time.

This runbook tells you how to run OpenTofu on the `terraform/bootstrap`, `terraform/cloudflare` and `terraform/tailscale` stacks. The stacks are in [Cloudflare](../reference/cloudflare.md#stacks).

Run each command in the stack folder, for example `cd terraform/cloudflare`.

## Preconditions

- The `.envrc` of the repository root has `export OP_ACCOUNT=<account UUID>`. The `account_uuid` field of `op account list --format json` gives the UUID.
- You ran `direnv allow` one time in each stack folder.
- After each pull, and before you enter a stack folder, you read the change to the files that load the secrets. `direnv allow` approves only the stack `.envrc`, so a change to these files takes effect without a new prompt:

  ```sh
  git diff ORIG_HEAD HEAD -- ':/terraform/*.envrc' ':/terraform/*.refs'
  ```

  After you check out another branch, use `main` in place of `ORIG_HEAD`.

## How the secrets load

When you enter a stack folder, direnv loads its `.envrc`. That file runs `use_op` on `op.refs` and `../backend.refs`. `use_op` is in `terraform/.envrc`. It runs `op inject` on the file, and 1Password asks you to approve the read. The refs files hold only `op://` references: see [Secrets Management](../reference/secrets.md#opentofu).

## 1. Plan and apply a stack

```sh
cd terraform/cloudflare
tofu init
tofu plan
tofu apply
```

Read the plan before you answer `yes`. To check that the live state matches the code, run `tofu plan -detailed-exitcode`. Exit 0 means no change, and exit 2 means a change.

## 2. Change a DNS record

1. Edit the `cloudflare_dns_record` resource in `terraform/cloudflare/zone-mrugesh-net.tf`. Write the full record name, for example `www.mrugesh.net`.
2. In `terraform/cloudflare`, run `tofu plan`.
3. Run `tofu apply`.

## 3. Adopt a record from the dashboard

1. Add a `cloudflare_dns_record` resource for the record in `terraform/cloudflare/zone-mrugesh-net.tf`.
2. In `terraform/cloudflare/imports.tf`, add a `record_ids` entry that matches the type and the full name of the record. If another record has the same type and name, also match on `content`, as the `spf-txt` entry does.
3. Add an `import` block for the resource, in the same form as the others.
4. Run `tofu plan`. The plan must show `1 to import, 0 to add, 0 to change, 0 to destroy`. If it shows a change, make the resource match the record in the dashboard, then run `tofu plan` again.
5. Run `tofu apply`.

## 4. First bootstrap apply

Do this one time only, in `terraform/bootstrap`. The first apply makes the R2 state bucket, so its state starts in a local file and moves to R2 at the end. Until then, direnv shows `op inject failed for ../backend.refs`, because its 1Password item does not exist yet.

1. Make sure that the first apply did not run:

   ```sh
   op item get Homelab-Tofu-State-R2 --vault 1P-CLI-AND-API
   ```

   Continue only if the output says `"Homelab-Tofu-State-R2" isn't an item in the "1P-CLI-AND-API" vault`. On any other output, stop. If the item shows, the first apply ran before.
2. Use a local backend for this run:

   ```sh
   printf 'terraform {\n  backend "local" {}\n}\n' > override.tf
   ```

3. Initialise and apply:

   ```sh
   tofu init -reconfigure
   tofu apply
   ```

4. Remove the local backend:

   ```sh
   rm override.tf
   ```

5. Load the R2 state keys that the apply wrote to 1Password:

   ```sh
   direnv reload
   ```

6. Move the state to R2. Run this command after the prompt comes back, because direnv loads the new keys at the next prompt:

   ```sh
   tofu init -migrate-state -force-copy
   ```

7. Check that R2 has the state. The command must exit 0:

   ```sh
   tofu plan -detailed-exitcode
   ```

8. Remove the local state:

   ```sh
   rm -f terraform.tfstate terraform.tfstate.backup
   ```

If step 3 fails partway, fix the cause and run step 3 again. Do not run step 1 again: the item can exist before the apply ends. If step 6 or step 7 fails, do not run step 8. The local state file is then the only record of the tokens.

## Failure modes

- **`direnv: error .envrc is blocked`.** You did not allow the stack `.envrc`. Run `direnv allow` in the stack folder.
- **`OP_ACCOUNT is empty`.** The `.envrc` of the repository root does not set it. Add `export OP_ACCOUNT=<account UUID>` to that file. Run `direnv allow` in the repository root, then `direnv reload` in the stack folder.
- **`op inject failed for ../backend.refs` after the first apply.** Run `op item get Homelab-Tofu-State-R2 --vault 1P-CLI-AND-API`. If the item shows, run `direnv reload` and approve the read. If the item is missing, stop. Do not run the first bootstrap apply again: the state is in R2.
- **`tofu` asks for `var.cloudflare_api_token` or another variable, or `init` fails with an S3 credential error.** A refs file did not load. Do not type a value. To see the cause, run `op inject --in-file op.refs >/dev/null` (or `../backend.refs`). Fix it, then run `direnv reload`.
- **`tofu init` says that the backend configuration changed.** The folder has a `.terraform` folder from an older backend, such as HCP Terraform. Run `tofu init -reconfigure`. In `terraform/bootstrap`, if `terraform.tfstate` exists, a first apply stopped before step 6. Do not reconfigure: run steps 5 to 8 of the first bootstrap apply.
- **A secret does not load, or loads short.** direnv reads each value as a dotenv value, so a `#`, a `$` or a space breaks it. Use letters and digits only in a value that you make, such as the state passphrase.
- **`Error acquiring the state lock`.** Another run holds the lock. Wait for it to end. Use `tofu force-unlock` only when no other run is active.
- **An import fails with `<zone ID>/none`.** No record, or two records, in the dashboard match the import. Make the dashboard match `zone-mrugesh-net.tf`.
- **`Instance cannot be destroyed` on `cloudflare_zone.mrugesh-net`.** A change in `terraform/cloudflare/main.tf` forces a new zone, and `prevent_destroy` stops the plan. Undo that change.
