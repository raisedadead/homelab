# Writing rules

This page tells you how to write a page in `docs/`.

## Choose the page

| Page | What it does | The reader |
| --- | --- | --- |
| `runbooks/` | Sets up, checks, repairs and undoes a service or a job | Has a task or a fault now |
| `reference/` | Gives the facts and rules of one part | Wants to look something up |
| `sites/` | Shows the live state of one site and how to operate it | Operates that site |
| [Architecture](architecture.md) | Shows how the parts fit | Wants to understand |
| [Index](index.md) | Links to each page | Looks for a page |

- Name a file after its task, part or site: `opentofu.md`, `secrets.md`.
- Add each new page to the [index](index.md).
- Show only the live state in the [site guide](sites/arpigesh.md), not the plan.

## Write

- Start with one sentence that says what the page covers.
- Use common words and short sentences. Give one instruction in each sentence.
- Use one term for one thing.
- Write a fact on one page, and link to it from the other pages.
- Remove history, reasons and internals, unless the reader needs them to decide.
- Keep task IDs, plans and notes out of the docs.
- Use a relative link for each page or file in this repository.
- Before you rename a heading, search for links to it.

## Public repository

- Do not write a secret, a private device name or a device ID.
- Write no 1Password reference beyond what [Secrets](reference/secrets.md#public-repository) allows.
- Obey the [list of values to keep out](reference/home-assistant.md#do-not-commit).
- Use a placeholder such as `<host>`.

## Steps and commands

- Put one action in each numbered step.
- Give one complete, literal command, as a person pastes it.
- Do not make the reader set a shell variable first. Use a placeholder such as `<LAN address>`. A hidden prompt or a variable that protects a secret is permitted.
- Say what the reader must replace, before the command.
- Write `ansible-playbook` with no wrapper before it, such as `uv run` or `direnv exec`, and no path to the tool. Run it from `ansible/`: direnv puts it on `PATH`.
- For the site host, use `-l home` and no `-i`: `ansible/.envrc` sets the inventory.
- Put one run in each step. Give the dry run first, as its own step, then the real run. If a dry run cannot work, say why.
- Use [one checkout for the whole command](runbooks/ansible-playbooks.md#usage).
- Run each command once before the page lands. If you did not run it, write **Not run** above it.
- After a step that can fail, add **You see** with the exact text or exit code.
- Put a warning before its step, never after it.

Homebridge is the critical service. If a command can restart or replace it, say so before the command:

```markdown
> [!WARNING]
> This command can restart or replace Homebridge.
```

## GitHub features

| Use | For |
| --- | --- |
| Alerts | A stop, a live change or a loss of data. One in each section at most, not in a list. |
| Task lists | The conditions before you start |
| `<details>` | Long files and rare cases |
| Mermaid | A flow with a branch, or with three or more systems |

## Runbook template

If a part does not apply, say why in one sentence. Keep a stop before a step that you cannot undo.

````markdown
# <Service or job>

<One sentence: what you get.>

**[Set up](#set-up)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

## Before you start

- [ ] <A condition that you can check.>

## Set up

1. <One action.>

   ```bash
   <one complete command>
   ```

   **You see:** <the exact text>.\
   **If not:** go to [Repair](#repair).

## Check

1. <One command that fails when the service does not work.>

## Repair

| You see | Do this |
| --- | --- |

## Undo

> [!CAUTION]
> <What you can lose.>

1. <One action.>
````

## Before a page lands

- [ ] Each path and link exists today.
- [ ] Each command was run once, or says **Not run**.
- [ ] Each command that can restart or replace Homebridge has its warning.
- [ ] The site guide shows only what is live.
- [ ] The index links to the page.
- [ ] You read the diff for private names and IDs. A scanner does not find all of them.
- [ ] `git diff --check` prints nothing.
- [ ] After the commit, the leak scan exits 0:

  ```bash
  gitleaks git --redact --no-banner --log-opts="--full-history HEAD" .
  ```
