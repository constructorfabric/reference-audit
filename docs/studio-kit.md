# Constructor Studio kit

`reference-audit` can also be installed as a [Constructor Studio](https://github.com/constructorfabric/studio)
**kit**. The kit adds one agent skill, `cf-reference-audit`, to a Studio project. The skill tells the
project's AI coding assistant how to audit a paper's references with the `reference-audit` CLI,
how to read the JSON report, and what it may and may not change afterwards.

The kit is optional. It does not change the Python package. The wheel on PyPI does not contain it,
and the CLI never reads it. You don't need Studio or `cfs` to use `reference-audit` on its own.

## What the kit contains

| File | What it is |
| --- | --- |
| [`.cf-studio-kit.toml`](../.cf-studio-kit.toml) | The kit manifest, at the repository root, so the repository itself is the kit source. |
| [`kit/skills/reference-audit/SKILL.md`](../kit/skills/reference-audit/SKILL.md) | The skill: prerequisites, how to run the audit, how to read each verdict, and the rules for reporting and fixing. |

The skill drives the CLI. The CLI is not bundled with the kit, so install it separately:

```bash
uv tool install reference-audit
```

If the CLI is missing, the skill tells the assistant to say so and offer this command. The
assistant installs it only with your approval.

## Installing the kit

In a project already set up with Studio (`cfs init`), install the kit from GitHub:

```bash
cfs kit install constructorfabric/reference-audit   # the latest GitHub release
cfs generate-agents      # publishes the skill to your assistant, e.g. .claude/skills/cf-reference-audit/
```

To install a specific version, append `@<ref>` with a release tag (for example `@v1.1`) or a branch.
Pick the tag of the CLI version you run, so the skill describes the options and report fields that
version has. The kit is included from release `v1.1` (reference-audit 1.1.0) onwards; `v1.0` and
earlier don't contain it.

Only the skill file is copied into the project (`.cf-studio/config/kits/reference-audit/`). The rest
of the repository is not.

To install from a local clone instead:

```bash
cfs kit install --path /path/to/reference-audit --install-mode copy
```

Then ask your assistant to *"check the references in paper.tex"*. Assistants also invoke the skill on
their own after they add or edit bibliography entries.

To update the kit, run `cfs kit update reference-audit` and then `cfs generate-agents`.

## Maintaining the kit

- The kit's `version` in `.cf-studio-kit.toml` equals the package version in `pyproject.toml`.
  Bump both together. `tests/test_studio_kit.py` fails when they differ.
- The skill names CLI options and JSON report fields. The same test checks that each option exists
  on `reference-audit audit` and that each field and verdict kind exists in the report models. When
  you rename an option or a report field, update the skill in the same change.
- Before releasing a kit change, check the manifest and run an end-to-end install into a scratch
  project:

  ```bash
  cfs kit normalize . --dry-run                     # the manifest is canonical and every source exists
  cd "$(mktemp -d)" && git init -q && cfs init --yes
  cfs kit install --path /path/to/reference-audit --install-mode copy
  cfs generate-agents --agent claude && cfs validate-kits
  ```

The kit is separate from how this repository uses Studio for its own governance
([Constructor Fabric](constructor-fabric.md)). This repository does not install its own kit.
