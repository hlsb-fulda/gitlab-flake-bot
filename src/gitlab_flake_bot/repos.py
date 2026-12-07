import os
import shutil
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from hashlib import blake2b
from typing import Iterator, Self

import sh
from gitlab.v4.objects import Project
from urllib.parse import urlparse, urlunparse

from . import platform
from .settings import settings


def _git_env():
    env = os.environ.copy()
    env["GIT_AUTHOR_NAME"] = platform.client.user.name
    env["GIT_AUTHOR_EMAIL"] = platform.client.user.commit_email

    return env


def _nix_env():
    url = urlparse(settings.gitlab.url)

    env = os.environ.copy()
    env["NIX_CONFIG"] = "\n".join(
        [
            "experimental-features = nix-command flakes",
            f"extra-access-tokens = {url.hostname}=PAT:{settings.gitlab.api_token_text}",
        ]
    )

    return env


@dataclass
class Worktree:
    repository: "Repository"
    path: Path

    @property
    def git(self):
        return sh.git.bake(_cwd=self.path, _env=_git_env())

    @property
    def nix(self):
        return sh.nix.bake(_cwd=self.path, _env=_nix_env())

    def is_dirty(self):
        diff = self.git.diff(quiet=True, exit_code=True, _ok_code=[0, 1], _return_cmd=True)
        return diff.exit_code != 0


@dataclass
class Repository:
    project: Project

    hash: str
    path: Path

    @classmethod
    def clone(cls: Self, project: Project) -> Self:
        cache = settings.cache / "repos"
        cache.mkdir(parents=True, exist_ok=True)

        hash = blake2b(digest_size=10)
        hash.update(settings.gitlab.url.encode())
        hash.update(project.path_with_namespace.encode())
        hash = hash.hexdigest()

        path = cache / hash

        url = urlparse(project.http_url_to_repo)
        url = url._replace(netloc=f"gitlab-ci-token:{settings.gitlab.api_token_text}@{url.netloc}")
        url = urlunparse(url)

        # We move the currently existing repository to a backup location but use it as a reference while cloning the latest
        # version. This ensures that we don't download too much data on each clone.
        shutil.rmtree(path.with_suffix(".old"), ignore_errors=True)
        if path.exists():
            path.rename(path.with_suffix(".old"))

        # Drop any worktrees left behind by a previous run that didn't get to clean up after itself - the base
        # repository they were registered against is being replaced above, so they're orphaned either way.
        shutil.rmtree(settings.cache / "worktrees" / hash, ignore_errors=True)

        sh.git.clone(
            url,
            path,
            reference_if_able=path.with_suffix(".old"),
            dissociate=True,
            depth=1,
            branch=project.default_branch,
            recurse_submodules=True,
        )

        shutil.rmtree(path.with_suffix(".old"), ignore_errors=True)

        return cls(
            project=project,
            hash=hash,
            path=path,
        )

    @property
    def git(self):
        return sh.git.bake(_cwd=self.path, _env=_git_env())

    @property
    def nix(self):
        return sh.nix.bake(_cwd=self.path, _env=_nix_env())

    def is_dirty(self):
        diff = self.git.diff(quiet=True, exit_code=True, _ok_code=[0, 1], _return_cmd=True)
        return diff.exit_code != 0

    @contextmanager
    def worktree(self, branch_name: str, commit: str) -> Iterator[Worktree]:
        cache = settings.cache / "worktrees" / self.hash
        cache.mkdir(parents=True, exist_ok=True)

        path = cache / f"{branch_name.replace('/', '-')}-{uuid.uuid4().hex[:8]}"

        # Clear out admin entries for worktrees that were never removed (e.g. a crashed previous run) - otherwise
        # `worktree add -B` below can fail if the branch is still marked as checked out elsewhere.
        self.git.worktree.prune()

        self.git.worktree.add("-B", branch_name, path, commit, force=True)
        try:
            yield Worktree(repository=self, path=path)
        finally:
            self.git.worktree.remove(path, force=True)
            shutil.rmtree(path, ignore_errors=True)
