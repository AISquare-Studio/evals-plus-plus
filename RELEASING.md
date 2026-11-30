# Releasing Evals++

Publishing a GitHub release uploads that version to PyPI. The
[Publish to PyPI](.github/workflows/publish-pypi.yml) workflow does the upload with PyPI's
trusted publishing, so there is no PyPI token in this repository or anywhere else.

## Cut a release

1. In a pull request, set `version` in `pyproject.toml` to the new version and move the
   lines under Unreleased in CHANGELOG.md to a section for it. Squash-merge it into
   `main` with CI green.
2. On GitHub, *Releases*, *Draft a new release*. Create the tag `v` plus that exact version
   (`v0.2.0` for 0.2.0, `v0.3.0rc1` for 0.3.0rc1) with `main` as its target, paste the
   CHANGELOG.md section as the notes, and publish. A pre-release publishes to PyPI too.
3. The workflow's build job uploads nothing unless:
   - the tag is `vX.Y.Z`, with an optional PEP 440 suffix such as `rc1`;
   - the tagged commit is on `main`;
   - the built sdist and wheel are `evals-plus-plus` at the version the tag names, read
     from their own metadata;
   - `twine check --strict` passes on both.

   Then the publish job uploads both files, with attestations, in the `pypi` environment.
4. Check `https://pypi.org/project/evals-plus-plus/X.Y.Z/`, then
   `pip install evals-plus-plus==X.Y.Z` in a clean venv.

A refused release uploaded nothing: fix the cause, delete the release and its tag, and
publish again. PyPI never takes the same version twice, even after a delete, so a
version that went out broken is yanked on PyPI and fixed in the next one.

The workflow pins build, twine and the hatchling it builds with. Move a pin on purpose,
in a commit of its own. Dependabot keeps the actions current.

## One-time setup

Done once, before the first release:

1. In this repository, *Settings*, *Environments*: an environment named `pypi`, with its
   deployment branches and tags limited to tags matching `v*`, and no secrets.
2. On PyPI, signed in as the account that is to own the project: *Account settings*,
   *Publishing*, *Add a new pending publisher*, *GitHub*, with PyPI project name
   `evals-plus-plus`, owner `AISquare-Studio`, repository `evals-plus-plus`, workflow
   `publish-pypi.yml` and environment `pypi`. The first upload creates the project and
   makes this its trusted publisher.

Renaming the workflow file or the environment stops publishing until the publisher on
PyPI is changed to match.
