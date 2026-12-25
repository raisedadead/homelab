# OpenTofu

This runbook lets you change DNS, or create the R2 state bucket, with OpenTofu.

**[Set up](#set-up)** · **[Plan and apply](#plan-and-apply-a-stack)** · **[Change a DNS record](#change-a-dns-record)** · **[Adopt a record](#adopt-a-record-from-the-dashboard)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

Run commands in the [stack folder](../reference/cloudflare.md#stacks), for example `terraform/cloudflare`.

## Before you start

- [ ] `OP_ACCOUNT` is set in the root `.envrc`, from `account_uuid` in `op account list --format json`.
- [ ] For the first bootstrap apply, `STATE_ITEM` and `STATE_VAULT` are set from the private backend references.
- [ ] After a pull, you reviewed the changes to the files below before you entered a stack. Changes to sourced files can take effect without a new `direnv allow` prompt. After you switch branches, compare with `main` instead of `ORIG_HEAD`.

  ```sh
  git diff ORIG_HEAD HEAD -- ':/terraform/*.envrc' ':/terraform/*.refs'
  ```

- [ ] You reviewed the `.envrc` of the stack and the files that it loads. Only then, run `direnv allow` in the stack.

### How the secrets load

Each stack loads `op.refs` and `../backend.refs` through `use_op` in `terraform/.envrc`. That helper calls `op inject`; approve the 1Password read. Keep only `op://` references in these files. See [Secrets Management](../reference/secrets.md#opentofu).

## Set up

Use these steps only for the first bootstrap apply. The first apply creates the R2 bucket with local state, then you migrate the state to R2. Run the commands in `terraform/bootstrap`.

> [!CAUTION]
> A second bootstrap can lose track of live resources and their state. If you are unsure at any step, stop.

1. Confirm that the intended account has no bootstrap resources.
2. Confirm that there is no prior bootstrap state, local or remote.
3. Check for the backend credentials.

   ```sh
   op item get "${STATE_ITEM:?}" --vault "${STATE_VAULT:?}" --account "${OP_ACCOUNT:?}" >/dev/null
   ```

   Continue only if 1Password explicitly says the item is missing from the intended vault. A missing item alone does not prove a fresh install.

4. Stop if `override.tf` exists.
5. Set up the local backend.

   ```sh
   printf 'terraform {\n  backend "local" {}\n}\n' > override.tf
   ```

6. Initialize the local backend.

   ```sh
   tofu init -reconfigure
   ```

7. Read the plan. Stop if it changes or deletes a resource that exists.

   **Not run**

   ```sh
   tofu plan
   ```

8. Apply. Approve only creation of the intended bootstrap resources, with no changes or deletions to existing resources.

   ```sh
   tofu apply
   ```

   **If not:** keep the local state and `override.tf`. Fix the cause, and review the plan against that state before you try again. The 1Password item can exist before the apply finishes.

9. After a successful apply, remove the `override.tf` that you created.
10. Run `direnv reload`, and wait for the prompt to load the new R2 keys.
11. Migrate the state. Before you approve the copy, confirm the local source and the intended empty R2 destination. Stop if remote state already exists.

    ```sh
    tofu init -migrate-state
    ```

    **If not:** keep the local state, and stop until you know which copy is authoritative.

12. Confirm that R2 holds the migrated state and that OpenTofu uses it.

    ```sh
    tofu plan -detailed-exitcode
    ```

    **You see:** exit code 0.\
    **If not:** keep the local state, and stop until you know which copy is authoritative.

13. Only then, delete `terraform.tfstate` and `terraform.tfstate.backup`.

## Plan and apply a stack

Keep state out of Git and shared logs.

1. Initialize the stack.

   ```sh
   tofu init
   ```

2. Read the plan. Stop on a deletion or replacement that you do not expect.

   ```sh
   tofu plan
   ```

3. Apply. Approve only the intended changes in the plan that `apply` shows.

   ```sh
   tofu apply
   ```

## Change a DNS record

1. Edit the `cloudflare_dns_record` in the zone file under `terraform/cloudflare/`. Use the full name, such as `www.example.net`.
2. Read [what to review in a DNS change](../reference/cloudflare.md#dns-records).
3. [Plan and apply the stack](#plan-and-apply-a-stack). Do that review in both plans, before you approve.

## Adopt a record from the dashboard

1. Add the `cloudflare_dns_record` to the zone file.
2. In `terraform/cloudflare/imports.tf`, add an `import` block and a `record_ids` entry. Match the type and full name. Add `content` if more than one record matches.
3. Plan the change.

   ```sh
   tofu plan
   ```

   **You see:** the intended record and `1 to import, 0 to add, 0 to change, 0 to destroy`.\
   **If not:** if the record would change, make the code match the existing record and plan again.

4. Apply. Approve only if this plan meets the same criteria.

   ```sh
   tofu apply
   ```

## Check

1. Compare the stack with the live state. This command changes nothing.

   ```sh
   tofu plan -detailed-exitcode
   ```

   **You see:** exit code 0 for no changes. Exit code 2 means changes, and 1 means an error.

## Repair

| You see | Do this |
| --- | --- |
| direnv blocked the stack | Review the files in [Before you start](#before-you-start), then run `direnv allow` in the stack. If `OP_ACCOUNT` is empty, set it in the root `.envrc`, allow that file from the root, then reload the stack. |
| `op inject failed for ../backend.refs` after bootstrap | Repeat only the [item lookup](#set-up) (step 3). If it succeeds, reload direnv and approve the read. Otherwise, stop and find the state and credentials. Do not run bootstrap again because an item is missing. |
| A variable prompt or an S3 credential error | Do not type a secret at the prompt. See [Secrets do not load](#secrets-do-not-load). |
| Backend configuration changed | See [Backend changed](#backend-changed). |
| State lock error | Wait for the active run. Force-unlock only a confirmed stale lock when no run is active. |
| Import returns `<zone ID>/none` | The lookup did not find exactly one match. Check the zone and refine the match. Do not edit live DNS to make an import work. |
| A plan destroys or replaces the zone | [`prevent_destroy`](../../terraform/cloudflare/main.tf) blocks such plans, but not in-place updates. Fix the plan. Do not bypass the guard. |

### Secrets do not load

1. Check `op inject --in-file op.refs >/dev/null`, or the same command with `../backend.refs`.
2. If injection succeeds but a value looks missing or truncated, run `direnv reload`.
3. Check what `use_op` exports in the stack.
4. Compare it with the referenced 1Password field, without printing either value.
5. Fix the loading problem. Do not replace or rotate the existing state encryption passphrase.

### Backend changed

Stop and locate the current state. Use `tofu init -reconfigure` only if the intended backend already holds it and no copy is needed. If you confirm that the bootstrap migration is still pending, use step 11 of [Set up](#set-up). A local file alone does not tell you whether the migration succeeded.

## Undo

> [!CAUTION]
> A revert that removes a resource block makes the apply delete that resource, also one with `prevent_destroy`. For an adopted record, that deletes the live DNS record. Stop on a deletion that you do not expect.

1. [Revert the commit on `main`, then apply again](../reference/changes.md#undo).

This page gives no undo for the first bootstrap apply, because its buckets hold the state and the backups.
