# OpenTofu

Use this runbook to change DNS or tailnet policy, or to create the R2 state bucket. Run commands in the [stack folder](../reference/cloudflare.md#stacks), for example `terraform/cloudflare`.

## Preconditions

- Set `OP_ACCOUNT` in the root `.envrc` from `account_uuid` in `op account list --format json`. For bootstrap, set `STATE_ITEM` and `STATE_VAULT` from the private backend references.
- After a pull, review changes to the files below before entering a stack. Changes to sourced files can take effect without a new `direnv allow` prompt. After switching branches, compare with `main` instead of `ORIG_HEAD`.

  ```sh
  git diff ORIG_HEAD HEAD -- ':/terraform/*.envrc' ':/terraform/*.refs'
  ```

- Run `direnv allow` in a stack only after reviewing its `.envrc` and the files it loads.

## How the secrets load

Each stack loads `op.refs` and `../backend.refs` through `use_op` in `terraform/.envrc`. That helper calls `op inject`; approve the 1Password read. Keep only `op://` references in these files. See [Secrets Management](../reference/secrets.md#opentofu).

## DNS apply hold

Do not apply any DNS change until the network owner reconciles the private DNS configuration, OpenTofu state and live records, and reviews a fresh plan from that reconciled configuration. Private record mappings are intentionally absent from this repository. An omitted mapping is not authorization to delete a record or remove it from state. Stop if the plan proposes any deletion or replacement caused by an omitted mapping; never apply it automatically. Keep private mappings and state out of Git and shared logs.

## 1. Plan and apply a stack

For DNS, complete the [DNS apply hold](#dns-apply-hold) before applying.

```sh
tofu init
tofu plan
tofu apply
```

Approve only the intended changes in the plan shown by `apply`. For a read-only comparison, `tofu plan -detailed-exitcode` returns 0 for no changes, 2 for changes and 1 for an error.

## 2. Change a DNS record

Edit the `cloudflare_dns_record` in the zone file under `terraform/cloudflare/`. Use the full name, such as `www.example.net`. [Review the DNS changes](../reference/cloudflare.md#dns-records) in both `plan` and `apply`.

## 3. Adopt a record from the dashboard

1. Add the `cloudflare_dns_record` to the zone file.
2. In `terraform/cloudflare/imports.tf`, add an `import` block and a `record_ids` entry. Match the type and full name; add `content` if more than one record matches.
3. Run `tofu plan`. Look for the intended record and `1 to import, 0 to add, 0 to change, 0 to destroy`. If the record would change, make the code match the existing record and plan again.
4. Complete the [DNS apply hold](#dns-apply-hold), then run `tofu apply` and approve only if its plan meets the same criteria.

## 4. First bootstrap apply

In `terraform/bootstrap`, first confirm that the intended account has no bootstrap resources and there is no prior bootstrap state, local or remote. If unsure, stop. The first apply creates the R2 bucket using local state, then you migrate it to R2.

1. Check for the backend credentials:

   ```sh
   op item get "${STATE_ITEM:?}" --vault "${STATE_VAULT:?}" --account "${OP_ACCOUNT:?}" >/dev/null
   ```

   Continue only if 1Password explicitly says the item is missing from the intended vault. A missing item alone does not prove a fresh install.
2. Stop if `override.tf` exists. Otherwise, set up the local backend:

   ```sh
   printf 'terraform {\n  backend "local" {}\n}\n' > override.tf
   tofu init -reconfigure
   ```

3. Run `tofu apply`. Approve only creation of the intended bootstrap resources, with no changes or deletions to existing resources.
4. After a successful apply, remove the `override.tf` you created. Run `direnv reload` and wait for the prompt to load the new R2 keys.
5. Run `tofu init -migrate-state`. Confirm the local source and intended empty R2 destination before approving the copy. Stop if remote state already exists.
6. Confirm R2 holds the migrated state and OpenTofu uses it. `tofu plan -detailed-exitcode` must return 0. Only then delete `terraform.tfstate` and `terraform.tfstate.backup`.

If the apply fails partway, keep the local state and override. Fix the cause and review the plan against that state before retrying. The 1Password item can exist before the apply finishes. If migration or verification fails, keep the local state and stop until you know which copy is authoritative.

## Failure modes

- **direnv blocked the stack.** Review the files in [Preconditions](#preconditions), then run `direnv allow` in the stack. If `OP_ACCOUNT` is empty, set it in the root `.envrc`, allow that file from the root, then reload the stack.
- **`op inject failed for ../backend.refs` after bootstrap.** Repeat only the [item lookup](#4-first-bootstrap-apply). If it succeeds, reload direnv and approve the read. Otherwise, stop and find the state and credentials. Do not rerun bootstrap because an item is missing.
- **Variable prompt or S3 credential error.** Do not type a secret at the prompt. Check `op inject --in-file op.refs >/dev/null` or the same command with `../backend.refs`. If injection succeeds but a value looks missing or truncated, check what `use_op` exports in the stack after `direnv reload`. Compare it with the referenced 1Password field without printing either value. Fix the loading problem; do not replace or rotate the existing state encryption passphrase.
- **Backend configuration changed.** Stop and locate the current state. Use `tofu init -reconfigure` only if the intended backend already holds it and no copy is needed. If you confirm bootstrap migration is still pending, use step 5 above. A local file alone does not tell you whether migration succeeded.
- **State lock error.** Wait for the active run. Force-unlock only a confirmed stale lock when no run is active.
- **Import returns `<zone ID>/none`.** The lookup did not find exactly one match. Check the zone and refine the match; do not edit live DNS to make an import work.
- **Zone replacement or destruction.** [`prevent_destroy`](../../terraform/cloudflare/main.tf) blocks plans that destroy or replace the zone, not in-place updates (terraform/cloudflare/main.tf:13). Fix the plan; do not bypass the guard.
