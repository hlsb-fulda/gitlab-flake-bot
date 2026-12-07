<p align="center">
  <img src="contrib/logo.png" alt="Gitlab Flake Bot" width="128" />
</p>

# Gitlab Flake Bot

---

Gitlab Flake Bot is a bot for Gitlab used to update flake inputs and create merge requests for updates.
The bot is quite similar to renovatebot but is strictly focused on NixOS flakes.

## Features

- Scans all GitLab projects the bot's account is a member of and finds those with a `flake.nix`
- Updates each flake input individually, each on its own branch and its own merge request
- Keeps update branches rebased on the target branch and reuses existing merge requests instead of opening duplicates
- Skips branches whose last commit wasn't created by the bot, so manual changes are never overwritten
- Supports per-project and per-input rules to ignore inputs, throttle how often they are updated, and control auto-merging
- Can automatically merge merge requests once their pipeline succeeds, if enabled

## How it works

For every accessible project, the bot:

1. Clones the repository (shallow, reusing a local cache to keep subsequent clones cheap)
2. Reads the current `flake.lock` metadata to find the inputs of the root flake
3. For each input that isn't ignored and hasn't been updated within its configured interval, runs `nix flake update <input>` in a dedicated git worktree checked out on a branch named `<branch_prefix><input>`
4. If the update produced changes, commits them as a single commit on top of the target branch and force-pushes the update branch
5. Opens a merge request for the branch, or updates the title of an existing one
6. Rebases the branch if GitLab reports it needs rebasing or has conflicts
7. If auto-merge is enabled and the pipeline succeeded, merges the merge request and removes the source branch

## Installation

This project is packaged as a Nix flake.

```sh
nix run github:fooker/gitlab-flake-bot -- --config /path/to/config.toml
```

It can also be added to a NixOS configuration by using the flake's `packages.<system>.gitlab-flake-bot` output, e.g. together with a systemd timer that invokes it periodically.

## Configuration

The bot is configured with a TOML file, passed with `--config` (defaults to `config.toml` in the current directory). See [`example/config.toml`](example/config.toml) for a complete example.

```toml
cache = "/var/cache/gitlab-flake-bot"

projects = ["group/*"]

commit_message = "chore(deps): Update {key} digest to {new.locked.rev}"
branch_prefix = "deps/"
auto_merge = true
interval = "1d"

[gitlab]
url = "https://gitlab.example.com"
api_token = "glpat-..."
# or read the token from a file instead of inlining it:
# api_token.file = "/run/secrets/gitlab-flake-bot/token"

[[rules]]
projects = ["group/legacy-*"]
inputs = ["nixpkgs"]
ignore = true

[[rules]]
inputs = ["some-frequently-changing-input"]
interval = "1h"
auto_merge = false
```

### Top-level settings

| Key              | Type               | Default                         | Description                                                                    |
|------------------|--------------------|----------------------------------|----------------------------------------------------------------------------------|
| `cache`          | path               | `/var/cache/gitlab-flake-bot`   | Directory used to cache cloned repositories and worktrees between runs          |
| `projects`       | list of glob       | `["*"]`                         | Which projects (by `namespace/path`) the bot operates on                       |
| `interval`       | duration or none    | `null`                          | Minimum time an input's lock must age before it is updated again, unless overridden by a rule |
| `commit_message` | string (required)  | -                                | Template for commit messages, see [Commit message template](#commit-message-template) |
| `branch_prefix`  | string             | `deps/`                         | Prefix used for update branch names (`<branch_prefix><input key>`)              |
| `auto_merge`     | bool               | `false`                         | Automatically merge a merge request once it is mergeable and its pipeline passed, unless overridden by a rule |
| `rules`          | list of rule       | `[]`                             | Per-project/per-input overrides, see [Rules](#rules)                           |
| `gitlab`         | table (required)   | -                                | GitLab connection settings, see below                                          |

### `[gitlab]` settings

| Key         | Type              | Default                   | Description                                                   |
|-------------|-------------------|----------------------------|-----------------------------------------------------------------|
| `url`       | string            | `https://gitlab.com`      | Base URL of the GitLab instance                                 |
| `api_token` | string or `{file}` | `null`                     | Personal/project access token used to authenticate, either given inline or read from a file at startup via `api_token.file` |

The token needs at least the `api` scope and Developer access (Maintainer if auto-merge is used) on the projects it should operate on, since it is used both for the GitLab API and for authenticating `git` and `nix` operations against the instance.

### Rules

Each entry under `rules` narrows its effect with `projects` and `inputs` glob lists (both default to `["*"]`, i.e. match everything) and then overrides behavior for anything that matches both:

| Key          | Type         | Default | Description                                                     |
|--------------|--------------|---------|--------------------------------------------------------------------|
| `projects`   | list of glob | `["*"]` | Which projects this rule applies to                                 |
| `inputs`     | list of glob | `["*"]` | Which flake inputs this rule applies to                             |
| `ignore`     | bool         | `false` | If `true`, matching inputs are never updated                        |
| `interval`   | duration     | -       | Overrides the top-level `interval` for matching inputs              |
| `auto_merge` | bool         | -       | Overrides the top-level `auto_merge` for matching inputs            |

The first rule matching both the project and the input wins; if no rule matches, the top-level settings apply.

Durations (`interval`) accept anything [`pytimeparse2`](https://pypi.org/project/pytimeparse2/) understands, e.g. `"1d"`, `"12h"`, `"30m"`.

### Commit message template

`commit_message` is formatted with [`str.format_map`](https://docs.python.org/3/library/stdtypes.html#str.format_map) against the input being updated, giving access to:

- `key` - the input's key in the flake (e.g. `nixpkgs`)
- `name` - the resolved node name in the lock file
- `old` / `new` - the lock entries before and after the update (e.g. `old.locked.rev`, `new.locked.lastModified`)

## Requirements

The bot shells out to `git` and `nix` (with `nix-command` and `flakes` enabled), so both need to be available on `PATH`. The Nix package wraps the application with both dependencies already set up.

## Contributing

`nix develop` drops you into a shell with `uv`, `ruff` and `pytest` available. From there:

```sh
uv sync --all-extras --dev   # install dependencies
uv run ruff check .          # lint
uv run pytest                # run tests
```

Please make sure linting and tests pass before opening a pull request.

## License

MIT, see [LICENSE](LICENSE).
