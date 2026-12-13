# Commits and pull requests

Before committing, review the staged diff and keep unrelated changes separate.
Use Conventional Commits for commit subjects and PR titles so squash merges
keep the same format.

- Write `type(scope): description` in English, at most 72 characters.
- Use feat, fix, test, refactor, perf, docs, build, ci, chore or revert.
- Name the affected subsystem (e.g. editor, transport, simulation, cli).
  Use a lowercase scope with letters, digits and hyphens.
- Start with an imperative verb and describe the actual change. Reserve
  `ci` for changes to CI itself, even when a CI failure prompted the fix.
- For breaking changes, use `type(scope)!: description` and explain the
  migration in a `BREAKING CHANGE:` footer.

Examples

- `fix(runtime): renew worker leases before expiry`
- `test(transport): cover backpressure during batched TCP delivery`
- `docs(editor): explain how to insert a component on a connection`
