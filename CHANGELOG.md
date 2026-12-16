# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- **Links in the documentation are underlined.** They were set apart by
  colour only, which some readers cannot see (the configuration page had 25
  such links).
- **SM033 no longer reports issues on GeneratedField or model to model fields** when specified
  with a default value

### Changed
- **Change SM033 messages** to refer to issue that can occur when deploying field with `default` but no `db_default`
  when migration to add field is applied but code that is aware of the new field is not deployed
  yet.

## [0.8.3] - 2026-12-12

### Fixed

- **`--no-color` and `NO_COLOR` are followed.** On a terminal the console
  report was always coloured: Django's `--no-color` flag and the `NO_COLOR`
  environment variable were ignored. Both now switch colour off, for the report
  and for the command's own messages, and `--force-color` colours a file or a
  pipe. Without any of them, nothing changes: a terminal is coloured, a file or
  a pipe is not.
- **Documentation text has enough contrast.** Links and the header title were
  at 2.81:1 in the light theme, where 4.5:1 is the minimum, and some secondary
  text and code colours sat just under it in both themes. The docs now use a
  darker green and slightly stronger secondary colours.

### Added

- `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), `ACCESSIBILITY.md`, issue
  forms and a pull request template.

## [0.8.2] - 2026-12-11

### Fixed

- **Docs: `APP_RULES` is described as it works.** The configuration guide said
  app settings take priority over global ones, with an example in which an
  empty app `ENABLED_CATEGORIES` re-enabled every rule for one app. App
  settings only switch more rules off; the global settings still apply, and
  the example did nothing. The guide now says so. Behaviour is unchanged.
- **Reports locate `RV0xx` and SM027 findings.** `--check-reverse` issues had
  no line number (GitLab Code Quality showed line 1, GitHub annotations and
  SARIF no line); they now point at the operation. SM027 had no file, so its
  SARIF result had no location and GitHub code scanning did not show it; it
  now names the first leaf migration's file.
- **GitLab fingerprints of `RV0xx` findings change once.** The GitLab Code
  Quality fingerprint includes the line number, which `RV0xx` findings now
  carry, so after upgrading GitLab shows each of them as resolved and reported
  again, once. Other findings keep their fingerprints.
- **`--diff` includes untracked migrations.** `git diff` lists tracked files
  only, so a migration that `makemigrations` had just written, before
  `git add`, was skipped and the run passed. Untracked migration files are now
  checked too, except those ignored by `.gitignore` or under a `site-packages`
  or `dist-packages` directory (a virtualenv inside the repository).
  `--since-commit` is unchanged.
- **`--new-only` reads applied migrations the way Django does.** It read the
  `django_migrations` rows directly, so a squashed migration whose replaced
  migrations were all applied counted as new (Django records the squash only
  at the next `migrate`), and its old operations were reported again. It now
  uses the migration loader's applied set, as the `BLOCK_UNSAFE` check does.
- **Django's own apps are recognised by package, and
  `--include-django-apps` includes them.** Only six labels (admin, auth,
  contenttypes, sessions, messages, staticfiles) were excluded, so with
  `django.contrib.sites` installed a PostgreSQL run failed on Django's own
  `sites/0002_alter_domain_unique` (SM021), and so did `migrate` under
  `BLOCK_UNSAFE` on a new database. Every installed `django.contrib.*` app is
  now excluded from `check_migrations`, the `BLOCK_UNSAFE` check, and
  `MigrationAnalyzer.analyze_all()` / `analyze_new_migrations()` when they get
  no `exclude_apps`. The default `EXCLUDED_APPS` also lists the six labels, so
  `--include-django-apps` changed nothing; it now includes Django's apps even
  when `EXCLUDED_APPS` names them (`--exclude-apps` still wins). A Django app
  named on the command line (`check_migrations sites`) is checked, as before.
- **An app label that is not installed is an error.** `check_migrations
  testap` (a typo) reported "No migration issues found!" and exited 0; it now
  raises `CommandError` with Django's message ("No installed app with label
  'testap'.", which suggests the label when given the app's module path), exit
  code 1.
- **Operations on a table created earlier in the same migration no longer
  fail the check.** For two models with a circular foreign key,
  `makemigrations` writes `CreateModel`s followed by `AddField`, `AddIndex` and
  `AddConstraint` in one migration; SM001, SM010 and SM011 reported ERRORs
  about existing rows and locks on tables that are new and empty. The rules
  about existing rows or locks on a table in use (SM001, SM004, SM005, SM009,
  SM010, SM011, SM013, SM017, SM020, SM021, SM022, SM030, SM033, SM040, SM041,
  SM056) now skip such operations, and SM054 does not count them. Other rules,
  such as SM018, still apply. The table stops counting as new after any
  `RunPython` or `RunSQL` (which may insert rows), and after the model is
  deleted or renamed.
- **SM017 no longer flags `AddConstraintNotValid`.** The
  `django.contrib.postgres` operation adds the constraint `NOT VALID`, the
  pattern SM017 recommends, but was reported as validating every row.
- **SM004 flags `AlterField` changes that rewrite or validate the table within
  one field type.** A `DecimalField` whose `decimal_places` changes or whose
  `max_digits` decreases (PostgreSQL rewrites the column, and the migration
  fails on values that no longer fit), and a `ForeignKey` going from
  `db_constraint=False` to `True` (adding the constraint validates every row),
  were treated as safe because the field class did not change.
- **SM001 flags a NOT NULL `ForeignKey` with `db_constraint=False`.** Such a
  field was skipped, but `db_constraint=False` only leaves out the FOREIGN KEY
  constraint: the column is still NOT NULL with no default, so adding it fails
  on a table that has rows.
- **SM018 flags `RunSQL` that runs `CONCURRENTLY` in an atomic migration.**
  `CREATE [UNIQUE] INDEX CONCURRENTLY`, `DROP INDEX CONCURRENTLY` and
  `REINDEX ... CONCURRENTLY` cannot run inside a transaction block, so such a
  migration failed at `migrate`; SM018 only recognised `AddIndexConcurrently`
  and `RemoveIndexConcurrently`.
- **A comment above a SQL statement no longer hides it.** SM048 (`TRUNCATE`),
  SM049 (`BEGIN`/`COMMIT`/`ROLLBACK`), SM050 (`DROP DATABASE`/`SCHEMA`) and
  SM038's data check matched the start of each statement, so
  `"-- cleanup\nTRUNCATE t"` or `"/* old */ DROP SCHEMA s"` passed. Leading
  `--` and `/* */` comments are now skipped before matching.

## [0.8.1] - 2026-12-01

### Added

- **`ENABLED_RULES` setting** (default empty, meaning every rule). Lists the
  only rules that run, including `RV0xx` and custom rules, so checks can be
  switched on one at a time. `DISABLED_RULES` and the category settings still
  apply on top. Unknown rule IDs are warned about. (#93, thanks
  @s-cooper18)

## [0.8.0] - 2026-11-30

### Added

- **`LINT_ON_MAKEMIGRATIONS` setting** (default `True`). Set it to `False` to
  stop `makemigrations` linting, the same as `--no-lint` on every run;
  `--lint-strict` still lints.
- **`BASELINE` setting.** Path to a baseline file whose issues do not block
  `migrate` under `BLOCK_UNSAFE` (needed on a fresh database, where every
  migration is unapplied). `check_migrations` still takes `--baseline`.
- **Django 5.2, Django 6.1 and Python 3.15** are now tested in CI and listed
  as supported. Django 5.2, the current LTS, was missing from both.
- **Migration-level suppression (`safe-migrations: ignore-migration ...`).**
  Suppresses a rule for a whole migration file, complementing the existing
  per-operation `ignore` directive. Opt-in and default-off; unknown rule IDs
  are warned about and suppress nothing.
- **Suppression reporting.** Every check an inline directive silences is now
  listed on stderr (`Suppressed N check(s) via inline comments:`) with the
  directive's file, line, rule, scope and reason, so a clean run cannot be
  confused with a silently skipped one. A directive that names rules gets one
  line per rule; an `all` directive gets a single `all` line. stderr keeps
  machine-readable stdout intact. Each line also names the operation an
  `ignore` directive silenced, and records are kept per (directive,
  operation), so the count is the number of checks that did not run.
- **Directives can name `RV0xx` and custom rule IDs.** Any ID of letters plus
  three digits is accepted (`ignore RV001`, `ignore MY001` for an
  `EXTRA_RULES` rule) and checked against the registered rules, including
  `EXTRA_RULES` and the `RV0xx` family; previously only `SM` IDs parsed, and a
  registered custom ID was warned about as unknown.
- **Malformed directives are reported.** A comment that starts with
  `# safe-migrations:` but does not parse logs a warning naming the file and
  line, as does an `ignore` directive that is not on or directly above an
  operation.

### Changed

- **Strict directive rules.** An `ignore` directive covers exactly one
  operation: the operation whose first line it ends, or else the next
  operation below it when only blank lines and comments (or the
  `operations = [` line) lie between them. The directive must be the whole
  comment: rule IDs (letters plus three digits, separated by commas or
  spaces) and an optional `-- reason`, nothing else. `ignore SM001 SM002`
  therefore suppresses both rules (previously only SM001). Where the 0.7
  reading would also suppress a rule, it still does in this release, with a
  warning (see Deprecated).

- **Inline directives are now anchored to real comments.** Directives are
  located with `tokenize` and matched from the start of the comment token, so
  the phrase no longer fires from inside docstrings or string literals, from a
  commented-out directive (`# # safe-migrations: ...`), or from a quoted
  mention in prose. Previously any occurrence anywhere in the file could
  silence an entire migration. A file that cannot be tokenised degrades to an
  anchored line scan instead of raising.
- **`ignore all` / `ignore-migration all` now also cover the `RV0xx`
  reverse-safety family**, matching the documented meaning of `all`.
  Previously `--check-reverse` findings were reported regardless.
- Migrations containing suppression comments are no longer served from (or
  written to) `--cache`, so the suppression report is complete on every run.
- Configuration warnings pick their "Did you mean ...?" hint with
  `difflib`, so the suggested name can differ from earlier releases for the
  same typo.
- Each migration file is parsed once per run to locate its operations,
  instead of once per operation.
- **Default severities:** SM012 is now WARNING (was ERROR) and SM033 is now
  INFO (was WARNING). PostgreSQL 12+ runs `ALTER TYPE ... ADD VALUE` inside a
  transaction; only using the new value before commit fails, and the message
  now says so. PostgreSQL 11+ and MySQL 8.0.12+ add a column with a constant
  default without rewriting rows, so SM033's "rewrites all existing rows" was
  wrong on current databases. Set `RULE_SEVERITY` to keep the old levels.

### Deprecated

- Lenient parsing of `ignore` directives (spill-over to neighbouring
  operations, a reason without `--`) still works in 0.8 with a warning; it
  will stop working in 0.9. The 0.7 reader applied a directive to the
  operations starting on its line and the two lines below it, and ignored any
  text after the first rule IDs, so `ignore SM001 reviewed by DBA` meant
  `ignore SM001` and `ignore allowed-by-reviewer` meant `ignore all`. Each
  warning names the directive, the operation and the strict form to use
  (`ignore SM001 -- reviewed by DBA`, or moving the directive onto the
  operation it should cover).
- These functions have no caller in the package and are not documented. They
  still work, emit a `DeprecationWarning`, and will be removed in 1.0:
  - `django_safe_migrations.utils.is_postgres()`, `is_mysql()`,
    `is_sqlite()` (use `get_db_vendor()`), `get_app_migrations()`,
    `get_unapplied_migrations()` (use
    `MigrationAnalyzer().analyze_new_migrations()`) and
    `get_operation_column_number()`;
  - `django_safe_migrations.conf.get_all_categories()` (use
    `list(RULE_CATEGORIES)`);
  - `django_safe_migrations.rules.get_rules_for_db()` (use
    `get_all_rules(db_vendor)`);
  - `django_safe_migrations.suppression.is_operation_suppressed()`,
    `is_migration_suppressed()` and `get_suppression_reason()` (use
    `find_operation_suppression()` / `find_migration_suppression()`);
  - `django_safe_migrations.watch.has_watchdog()`.

### Fixed

- `django_safe_migrations.analyzer.is_operation_suppressed`, importable in
  0.7.1, is importable again (the migration-level suppression change had
  dropped the import). It is deprecated like `suppression.is_operation_suppressed`.
- **`--diff` / `--since-commit` read the migration files once.** They built a
  `MigrationLoader` for every changed migration (and another for each
  `AlterField`), and with `--cache` keyed each entry on the migration's own
  file, so editing an ancestor did not invalidate it. One loader is now shared
  and the cache key covers the dependencies, as in a whole-app run. The first
  `--diff --cache` run after upgrading recomputes its entries. Findings are
  unchanged.
- **`makemigrations` lint output goes to stderr.** It was written to stdout,
  after Django's own output, so `makemigrations --scriptable` (which should
  print only the new file paths) printed the lint report too. Scripts that read
  the lint report from stdout must read stderr instead.
- **`--watch` applies the other options.** Each run ignored every other
  option and printed a console report of all apps. It now runs the command
  with the options given (app labels, `--format`, `--output`,
  `--check-reverse`, `--exclude-apps`, ...). A run that finds errors, or
  fails, is reported and watching continues.
- **`DISABLED_RULES` turns off `RV0xx` rules.** `--check-reverse` findings
  ignored `DISABLED_RULES`, so with `--fail-on-warning` every `AddField`
  failed the build with no off-switch. Global and per-app `DISABLED_RULES`
  now apply; category settings still do not (RV rules have no category).
- **Configuration warnings catch the common mistakes.** `check_migrations`
  now warns about an unknown setting (`DISABLE_RULES` → "Did you mean
  `DISABLED_RULES`?"), at the top level and in `APP_RULES` entries; a string
  where a list is expected (one warning, not one per character); an invalid
  severity such as `"low"` (it was, and still is, ignored); and unknown IDs in
  `WARNINGS_AS_ERRORS`. `RV0xx` IDs are no longer called unknown in
  `DISABLED_RULES` / `WARNINGS_AS_ERRORS`. These are log warnings only; exit
  codes do not change.
- **`SAFE_MIGRATIONS = None`** is treated as no configuration instead of
  raising `TypeError`.
- **`BLOCK_UNSAFE` blocks only `migrate`, and only for migrations not yet
  applied.** The system check analysed every migration, applied or not, and
  ran for every command with system checks: `check_migrations` itself,
  `makemigrations`, `runserver`, `createsuperuser`, `dumpdata`, ... One ERROR
  in a migration that ran long ago blocked the project. It is now a
  `database`-tagged check that runs only when a command names a database
  (`migrate`, `check --database`), and it analyses the migrations missing from
  that database's `django_migrations` table. The setting keeps its name and
  meaning: `migrate` still refuses to apply an unsafe migration.
- **SM027 (missing merge migration) now runs.** It was documented as an
  ERROR but its graph check was never called. A whole-app analysis now
  reports an app with more than one leaf migration. Such an app cannot run
  `migrate` until the conflict is merged, so no working project starts
  failing; the finding arrives earlier, at lint time.
- Rule false positives:
  - **SM001** no longer flags `AddField` of a `ManyToManyField` (a join table,
    not a column) or a `GeneratedField`.
  - **SM024** no longer flags the parameterised `RunSQL([(sql, params)])` form
    or `'{...}'` JSON-path / array literals (`jsonb_set(data, '{address}',
    ...)`, `data #>> '{a}'`, `'{a}'::text[]`).
  - **SM049** no longer flags `BEGIN`/`END` inside a dollar-quoted PL/pgSQL
    body. The statement splitter shared by the RunSQL rules (SM035, SM036,
    SM038, SM047, SM048, SM049, SM050) ignores `;` inside quoted text,
    dollar-quoted bodies and comments.
  - **SM026** no longer flags `.all().update(...)` / `.all().delete()`, which
    load no rows.
  - **SM019** checks the column a field creates: a relation named `user`
    (column `user_id`) is no longer flagged, and `db_column="order"` is.
  - **SM035** runs only for PostgreSQL; it suggested `SET lock_timeout` on
    MySQL and SQLite, where that statement is invalid.
  - **SM015** no longer says `unique_together` is deprecated (it is not).
- **SM037** also catches a model imported at the top of the migration module
  and used inside the RunPython function (INFO).
- **The standalone `check-migrations` CLI (and the pre-commit hook) now runs
  the `check_migrations` management command**, so it behaves exactly like
  `manage.py check_migrations`:
  - it honours `SAFE_MIGRATIONS["EXCLUDED_APPS"]`, which it used to ignore
    (an excluded app's issues were reported);
  - `--diff` / `--since-commit` analyse and report only the changed
    migrations, instead of analysing each changed migration's whole app and
    printing suppressions from unchanged migrations; a changed file that does
    not resolve to a migration is skipped with a warning;
  - `--output` / `-o` is available, as documented;
  - `--include-django-apps` follows the command: Django's own apps stay
    excluded while they are in `EXCLUDED_APPS` (they are in its default);
  - the help shows `check-migrations` as the program name, and stdout ends
    with the same blank line as the command's.

  `-v` / `-i` remain aliases for `--verbose` / `--interactive`.
- **SARIF output is valid SARIF 2.1.0.** Each result with a suggestion carried
  `fixes: [{description}]` without the `artifactChanges` the schema requires,
  so the document failed validation (and risks rejection by GitHub Code
  Scanning). The suggestion now goes in the result's
  `properties.suggestion`. The rules list also declares `RV0xx`,
  `EXTRA_RULES` and any other rule a result references (results used to
  point at undeclared IDs), and each rule's `helpUri` links to its own
  section of the rules reference.
- **GitHub annotations, GitLab Code Quality and the GitHub PR comment use
  repository-relative paths**, like SARIF already did. They printed the
  absolute path Django reports (e.g. `/home/runner/work/...`), which GitLab
  cannot map to a file in the merge request. GitLab fingerprints do not
  include the path and are unchanged. JSON and console output keep absolute
  paths.
- `ignore SM0010` (an ID followed by another digit) no longer suppresses
  SM001; it is reported as malformed and suppresses nothing.
- With `--check-reverse`, an `all` directive was reported both as `all` and
  once per `RV0xx` rule; the reverse pass now uses the same label and
  de-duplication as the forward pass.

## [0.7.1] - 2026-06-05

### Added

- **`--since-commit COMMIT`.** Check only migrations changed in the committed
  range `COMMIT..HEAD`. Unlike `--diff` (which compares against the working
  tree), uncommitted edits are ignored — suited to incremental CI that lints
  only what was committed since the last green build. Mutually exclusive with
  `--diff`.
- **`--cache` / `--cache-file PATH`.** Opt-in result caching that skips
  re-analysing unchanged migrations on repeat runs. Each migration is keyed on
  a dependency-aware content hash (its own file plus its transitive
  dependencies), and the whole cache is namespaced by a fingerprint of the
  package version, active rules, database vendor, Django version, `USE_TZ` and
  resolved config — so upgrades or config changes never serve stale results.
  Best-effort: a corrupt cache file is ignored, not fatal.
- **`--check-reverse`.** Also analyse each migration's rollback path and report
  destructive reverse operations under a new `RV0xx` family: `RV001`
  (`AddField` → `DROP COLUMN`), `RV002` (`CreateModel` → `DROP TABLE`), `RV003`
  (`AddIndex` → `DROP INDEX`), `RV004` (`AddConstraint` → `DROP CONSTRAINT`).
  Distinct from `SM007`/`SM016` (which flag operations that cannot be reversed
  at all); fires only when the flag is given.
- **`--classify-phase`.** Classify each migration into a deployment phase —
  `expand` (additive), `contract` (destructive / in-place), `data`
  (`RunPython`/`RunSQL`), `mixed`, or `empty` — to support expand–contract
  (blue-green / rolling) deploys. Informational report mode (console or
  `--format=json`); always exits 0.
- **`--format=github-pr` reporter.** Renders a Markdown summary grouped by
  migration file, suitable for posting as a single pull-request comment (e.g.
  `gh pr comment --body-file`). Performs no network I/O; reports
  "No migration safety issues found." when clean so it doubles as a green check.

## [0.7.0] - 2026-06-04

### Added

- **Django-version gating for rules.** Rules may declare a
  `django_min_version` and are skipped when the installed Django is older —
  groundwork for version-specific rules.
- **Migration-level rules.** Rules may implement `check_migration(migration)`,
  run once per migration over all operations, enabling cross-operation checks.
- **`pyproject.toml` configuration.** A `[tool.django_safe_migrations]` section
  is read as an alternative to the `SAFE_MIGRATIONS` Django setting (settings
  take precedence). Useful for CLI / pre-commit usage. Requires Python 3.11+ or
  the `tomli` package.
- **`--database-vendor` / `DATABASE_VENDOR`.** Override the auto-detected
  database vendor so you can develop on SQLite but lint for PostgreSQL.
- **`--warnings-as-errors` / `WARNINGS_AS_ERRORS`.** Promote specific
  warning-level rules to build failures (more granular than `--fail-on-warning`).
- **Migrate-blocking system check (`BLOCK_UNSAFE`).** When enabled, an opt-in
  Django system check reports ERROR-level migration issues, so `migrate` (and
  other commands) refuse to run while unsafe migrations exist. Disabled by
  default and guarded so it never crashes a command.
- **Lint on `makemigrations`.** Installing the app makes `makemigrations`
  analyse newly generated migrations and warn about safety issues. It is
  warn-only by default (`--lint-strict` to fail, `--no-lint` to skip) and can
  never break `makemigrations` itself.
- **SM037** `direct_model_import_in_runpython` (INFO): a RunPython function that
  imports a model directly instead of using `apps.get_model()` breaks on a
  fresh database.
- **SM038** `mixed_schema_and_data_operations` (WARNING): mixing schema changes
  and data operations (RunPython / RunSQL DML) in one migration extends lock
  duration.
- **SM054** `multiple_heavy_ops_same_table` (INFO): three or more heavy schema
  operations on the same table in one migration hold the lock for their
  combined duration.
- **SM042** `alter_composite_primary_key` (ERROR, Django 5.2+): Django cannot
  migrate a table to/from a `CompositePrimaryKey` after creation — the
  generated migration fails at `migrate` time.
- **SM047** `constraint_missing_not_valid` (WARNING, PostgreSQL): RunSQL that
  adds a CHECK/FOREIGN KEY constraint without `NOT VALID` scans the whole table
  under an ACCESS EXCLUSIVE lock.
- **SM048** `truncate_in_runsql` (WARNING): `TRUNCATE` in a migration deletes
  all table data (and `CASCADE` deletes from referencing tables).
- **SM049** `transaction_nesting_in_runsql` (ERROR): explicit
  `BEGIN`/`COMMIT`/`ROLLBACK` in RunSQL inside an atomic migration creates a
  nested transaction.
- **SM050** `drop_database_in_runsql` (ERROR): `DROP DATABASE`/`DROP SCHEMA` in
  a migration is catastrophic.
- **SM040** `volatile_default_with_unique` (ERROR): adding a field with
  `unique=True` and a callable default writes the same value to every existing
  row, violating uniqueness.
- **SM041** `adding_stored_generated_field` (WARNING, Django 5.0+): adding a
  stored `GeneratedField` rewrites the whole table.
- **SM056** `adding_exclusion_constraint` (WARNING, PostgreSQL): exclusion
  constraints cannot use `NOT VALID`; adding one scans the whole table under an
  ACCESS EXCLUSIVE lock.

### Changed

- **SM004** (`alter_column_type`): no longer warns on known-safe PostgreSQL
  cross-type conversions (currently `CharField`→`TextField`, i.e. `varchar`→
  `text`), which are metadata-only. (This is the SM057 enhancement.)

## [0.6.3] - 2026-06-04

### Fixed

- Fix `--diff` misidentifying app labels when `AppConfig.label` differs from
  the package directory name. The app label is now resolved via Django's app
  registry (`AppConfig.path`) instead of assuming directory name equals label.
  (Thanks @Sticky-Bits.)
- Standalone CLI: when `DJANGO_SETTINGS_MODULE` is set but `django.setup()`
  fails (e.g. an import error in settings or an installed app), report the
  actual error instead of swallowing it and printing a misleading "please set
  `DJANGO_SETTINGS_MODULE`" message.

## [0.6.2] - 2026-06-04

### Fixed

- **SM004**: stop flagging a `CharField` `max_length` *increase* as a table
  rewrite (it is metadata-only on PostgreSQL), and start flagging
  `db_collation` and `db_index` changes, which do rewrite/lock the table.
- **SM012**: detect `ALTER TYPE ... ADD VALUE` when the enum type name is
  schema-qualified (`myschema.my_enum`) or double-quoted (`"My Enum"`).
- **SM022**: flag `datetime.date.today` as an expensive per-row default
  (its bare `__name__` is `today`, which was missing from the slow-callable
  list).
- **SM024**: the fix suggestion no longer recommends `migrations.RunSQL(...,
  params=...)`, which raises `TypeError` because `RunSQL` has no `params`
  argument; it now points to `RunPython` with a parameterized cursor.
- **SARIF reporter**: emit forward-slashed, repository-root-relative artifact
  URIs and drop the undeclared `%SRCROOT%` `uriBaseId`, which is invalid SARIF
  that GitHub Code Scanning rejects.
- **GitHub reporter**: escape `:` and `,` (in addition to `%`/`\r`/`\n`) in the
  `file=` and `title=` annotation properties, so paths/titles containing those
  characters (e.g. a Windows drive path) no longer corrupt the workflow command.
- **GitLab reporter**: include the line number and message in the Code Quality
  fingerprint so two distinct findings on the same operation are no longer
  given identical fingerprints (which made GitLab drop one).
- **Baseline**: record and match an `operation_index` so baselining one issue
  in a migration that has several operations of the same type (e.g. multiple
  `RunSQL` ops) no longer suppresses all of them. Baseline files are now
  version 2; legacy (version 1) files keep their previous, broader matching.
- **SM035**: only treat a `SET lock_timeout` as protection when it runs
  *before* the DDL (earlier in the SQL list, or in an earlier operation). A
  lock_timeout set after the DDL no longer silences the rule (false negative).
- **SM036**: evaluate each SQL statement independently, so a bare
  `CREATE`/`DROP TABLE` is flagged even when a sibling statement in the same
  `RunSQL` already uses `IF [NOT] EXISTS` (previously a sibling masked it).

### Changed

- **SM028**: now also detects 32-bit `IntegerField` and `SmallIntegerField`
  primary keys (previously only `AutoField`/`SmallAutoField`), matching the
  rule's stated intent.
- Add `SM017` to the `postgresql` rule category (it is PostgreSQL-only via
  `db_vendors` but was missing from the category map).
- **Release pipeline**: the PyPI publish workflow now runs the test suite and
  verifies the git tag matches `__version__` before publishing, and runs
  `twine check` on the built artifacts. A tag no longer publishes to PyPI when
  tests fail or the version is mismatched.
- **CI**: bump `actions/setup-python` from v5 to v6 (runs on Node 24,
  resolving the Node 20 runtime deprecation).

## [0.6.1] - 2026-06-03

### Fixed

- Fix version desync: `__version__` was stuck at `0.5.2` while the package
  shipped as `0.6.0`, which mislabeled the SARIF reporter's tool driver
  version in GitHub Code Scanning. Bumped to `0.6.1` and added a test that
  asserts `__version__` matches the `pyproject.toml` version.
- Analyze operations wrapped in `SeparateDatabaseAndState`. Previously, unsafe
  database operations hidden inside the wrapper (e.g. a NOT NULL `AddField`, a
  non-concurrent `AddIndex`, an `AddConstraint`) were silently skipped.
- `--new-only` now honors `EXCLUDED_APPS` and the default Django built-in app
  exclusion, consistent with a full run. Previously it scanned every app,
  including `admin`/`auth`/etc.
- Settings-level `FAIL_ON_WARNING` is now honored by both the management
  command and the standalone CLI exit codes (previously only the
  `--fail-on-warning` flag had any effect).
- `--diff` no longer aborts the entire run when a changed file does not resolve
  to a known migration (custom `AppConfig.label`, an app not in
  `INSTALLED_APPS`, or a non-migration `.py` under a `migrations/` directory).
  Such files are skipped with a warning. The standalone CLI now also reports
  `DiffError` cleanly (exit 2) instead of an uncaught traceback.

### Security

- `--diff BASE_REF` now rejects refs beginning with `-`, preventing git
  argument injection (e.g. `--output=<file>`, which could make git write the
  diff to an arbitrary path).

### Performance

- Resolve the old-field state for `AlterField` once per operation instead of
  once per rule, and build the `MigrationLoader` once per analysis run and
  reuse it instead of rebuilding it for every app and every `AlterField`. This
  removes an O(rules × migrations) blow-up in field-state resolution.

## [0.6.0] - 2026-03-24

### Added

- Add Python 3.14 support (#38). Added to CI matrix (against Django 6.0),
  pyproject.toml classifiers, black target-version, and Docker test runner.

### Fixed

- Fix `--diff` silently passing when the target branch does not exist (#36).
  `get_changed_migration_files` now raises `DiffError` instead of returning an
  empty list, and the management command exits with code 2 and a clear message.
- Fix `--diff` analyzing all migrations in each changed app (#35). The command
  now loads and checks only the specific changed migrations instead of calling
  `analyze_app()` on the entire app.
- Fix `EXCLUDED_APPS` from `SAFE_MIGRATIONS` settings being ignored by the
  `check_migrations` command (#39). The CLI `--exclude-apps` argument is now
  merged with the settings-level list.

## [0.5.2] - 2026-02-12

### Fixed

- Fix KeyError when project contains squashed migrations (#33). The analyzer
  now reads migration objects directly from `disk_migrations` instead of
  `get_migration()` which relies on `graph.nodes` where replaced/squashed
  migrations may have been removed by Django's graph processing.

## [0.5.1] - 2026-02-08

### Documentation

- Updated all documentation files to reflect v0.5.0 features (SM028-SM036, baseline, diff, interactive, watch, verbose, GitLab reporter)
- Added 9 new rule sections to docs/rules.md (SM028-SM036)
- Updated docs/detected-patterns.md with SM028, SM030, SM033, SM035 examples
- Updated docs/configuration.md with new CLI options (--diff, --baseline, --interactive, --watch, --verbose, --list-rules)
- Updated docs/api.md with GitLabReporter, SarifReporter, and baseline/diff/interactive APIs
- Updated docs/ci_integration.md with GitLab Code Quality, diff mode, and baseline CI examples
- Updated docs/architecture.md with new modules (baseline.py, diff.py, interactive.py, watch.py, gitlab.py)
- Updated docs/quickstart.md and docs/troubleshooting.md with new features
- Updated docs/index.md feature list (36 rules, new modes)
- Added v0.5.0 and v0.6.0 roadmap documents

## [0.5.0] - 2026-02-05

### Added

- **9 New Rules** (SM028-SM036):
  - SM028: `prefer_bigint_over_int` — Warns when using 32-bit AutoField/IntegerField as primary key (WARNING)
  - SM029: `drop_not_null` — Warns when AlterField changes null=False to null=True (WARNING)
  - SM030: `require_concurrent_index_delete` — Detects RemoveIndex without CONCURRENTLY on PostgreSQL (ERROR)
  - SM031: `prefer_text_over_varchar` — Suggests TextField over CharField on PostgreSQL (INFO)
  - SM032: `prefer_timestamptz` — Warns about DateTimeField when USE_TZ=False (INFO)
  - SM033: `adding_field_with_default` — Warns about NOT NULL field with Python default causing row rewrite (WARNING)
  - SM034: `prefer_identity` — Suggests IDENTITY columns over SERIAL on PostgreSQL for Django < 4.0 (INFO)
  - SM035: `require_lock_timeout` — Suggests setting lock_timeout for DDL in RunSQL (INFO)
  - SM036: `prefer_if_exists` — Suggests IF [NOT] EXISTS for CREATE/DROP TABLE in RunSQL (INFO)

- **Baseline Support**: Generate and use baseline files to suppress existing issues:
  ```bash
  python manage.py check_migrations --generate-baseline .migration-baseline.json
  python manage.py check_migrations --baseline .migration-baseline.json
  ```

- **Diff Mode**: Only check migrations changed since a base branch:
  ```bash
  python manage.py check_migrations --diff
  python manage.py check_migrations --diff main
  ```

- **Interactive Mode**: Review issues one-by-one with keep/skip/fix/quit options:
  ```bash
  python manage.py check_migrations --interactive
  ```

- **Watch Mode**: Continuously watch migration files and re-run analysis on changes:
  ```bash
  pip install django-safe-migrations[watch]
  python manage.py check_migrations --watch
  ```

- **Verbose Mode**: Show progress information during analysis:
  ```bash
  python manage.py check_migrations --verbose
  ```

- **GitLab Code Quality Reporter**: Output in GitLab Code Quality format:
  ```bash
  python manage.py check_migrations --format=gitlab
  ```

### Changed

- **SM001**: UUIDField no longer unconditionally whitelisted; now requires explicit `default` or `db_default`
- **SM001**: Recognizes `db_default` (Django 5.0+) as a valid default
- **SM004**: Reduced false positives with before-state resolution for AlterField
- **SM012**: Regex narrowed to only match `ALTER TYPE ... ADD VALUE` pattern
- **SM013**: Before-state resolution prevents false positives on increasing max_length
- **SM019**: Removed non-reserved words from keyword list (`type`, `name`, `status`, etc.)
- **SM020**: Before-state resolution skips if field was already NOT NULL
- **SM021**: Before-state resolution skips if field was already unique
- **SM022**: Uses exact match instead of substring match for slow callables
- **SM024**: Patterns exclude LIKE and empty braces to reduce false positives
- **SM027**: Converted from standalone function to BaseRule subclass

### Fixed

- **SARIF reporter**: `helpUri` now points to valid docs URL; file paths are relative with `%SRCROOT%`
- **Console reporter**: Unicode symbols gracefully degrade on non-UTF-8 terminals
- **GitHub reporter**: Operation strings are properly escaped in annotation titles
- **JSON reporter**: Removed duplicate `_get_summary()`, reuses `MigrationAnalyzer.get_summary()`
- **PostGIS detection**: `postgis` vendor now correctly maps to `postgresql` rules
- **`get_db_vendor`**: Logs warning instead of silently returning `"unknown"` on error
- **SM023**: Removed dead `through != "auto"` branch
- **Suppression validation**: Warns on non-existent rule IDs in ignore comments

### Improved

- **Test quality**: Removed try/except/pass patterns, tautological assertions, and silent skips
- **Integration tests**: Proper assertions instead of catch-and-ignore patterns
- **Performance test thresholds**: Relaxed for CI runner variability

## [0.4.0] - 2026-01-20

### Added

- **8 New Rules**:
  - SM020: Detects `AlterField` with `null=False` without data backfill (ERROR)
  - SM021: Detects adding `unique=True` via `AlterField` which locks table (ERROR, PostgreSQL)
  - SM022: Warns about expensive callable defaults like `timezone.now` (WARNING)
  - SM023: Informational notice when adding `ManyToManyField` (INFO)
  - SM024: Detects SQL injection patterns in `RunSQL` operations (ERROR)
  - SM025: Warns about `ForeignKey` with explicit `db_index=False` (WARNING)
  - SM026: Warns about `RunPython` using `.all()` without batching (WARNING)
  - SM027: Detects missing merge migrations (multiple leaf nodes per app) (ERROR)

- **`--list-rules` Command**: List all available rules with severity, categories, and database support:

  ```bash
  python manage.py check_migrations --list-rules
  python manage.py check_migrations --list-rules --format=json
  ```

- **Configuration Validation**: Invalid rule IDs and category names are now validated on startup with typo suggestions:

  ```
  Configuration warning: Unknown rule ID in DISABLED_RULES: 'SM00'. Did you mean 'SM001'?
  ```

- **Custom Rule Plugin System**: Load custom rules via `EXTRA_RULES` setting:

  ```python
  SAFE_MIGRATIONS = {
      "EXTRA_RULES": [
          "myproject.rules.CustomRule",
      ]
  }
  ```

- **New Rule Categories**:
  - `relations`: Rules for foreign keys and many-to-many relationships
  - `security`: SQL injection detection rules
  - `performance`: Rules for expensive operations

- **Better CLI Help**: Added examples and documentation link to CLI epilog

### Changed

- **CI/CD Improvements**:
  - Updated `codecov/codecov-action` from v4 to v5
  - Added `pip-audit` security scanning job

### Documentation

- Updated rules index with new rules SM020-SM027
- Added custom rules documentation

## [0.3.0] - 2026-01-20

### Added

- **New Rules**:
  - SM018: Detects `AddIndexConcurrently` / `RemoveIndexConcurrently` in atomic migrations (PostgreSQL). These operations require `atomic = False`.
  - SM019: Warns when column names are SQL reserved keywords (user, order, group, type, etc.).

- **Rule Categories**: Group related rules for bulk enable/disable:
  - Categories: `postgresql`, `indexes`, `constraints`, `destructive`, `locking`, `data-loss`, `reversibility`, `data-migrations`, `high-risk`, `informational`, `naming`, `schema-changes`
  - New settings: `DISABLED_CATEGORIES`, `ENABLED_CATEGORIES`

- **Per-App Configuration**: Configure rules differently per Django app via `APP_RULES` setting:
  - Per-app `DISABLED_RULES`, `DISABLED_CATEGORIES`, `ENABLED_CATEGORIES`
  - Per-app `RULE_SEVERITY` overrides

- **Debug Logging**: Comprehensive logging throughout the analyzer for troubleshooting. Enable with:
  ```python
  LOGGING = {
      'loggers': {
          'django_safe_migrations': {'level': 'DEBUG'},
      },
  }
  ```

### Changed

- **AST-Based Line Detection**: More accurate line number detection using Python AST parsing instead of bracket counting. Handles comments, multi-line strings, and complex formatting.

- **Smarter AlterField Detection (SM004)**: Reduced false positives by detecting safe changes:
  - Adding `null=True` (safe)
  - `TextField` alterations (usually metadata only)
  - `BooleanField` alterations (typically safe)

### Documentation

- Updated configuration guide with category and per-app settings.
- Added rule documentation for SM018 and SM019.
- Updated rules index with new rules.

## [0.2.0] - 2026-01-19

### Added

- **SARIF Reporter**: Output migration issues in SARIF 2.1.0 format for GitHub Code Scanning integration.
- **Inline Suppression Comments**: Suppress specific rules per-operation using `# safe-migrations: ignore SM001` comments.
- **Pre-commit Hook**: Official `.pre-commit-hooks.yaml` for repository-wide pre-commit integration.
- **Django Compatibility Documentation**: Dedicated page documenting version support and API differences.
- **Rule Documentation**: Comprehensive "Why Each Rule Exists" pages for all 17 rules (SM001-SM017).
- **Markdown Linting**: Added markdownlint and mdformat for consistent documentation formatting.

### Changed

- Management command now supports `--format=sarif` and `--output/-o` options for file output.

### Documentation

- Added GitHub Code Scanning integration guide.
- Added pre-commit hook integration guide.
- Added Safe Migration Patterns reference page.
- Added Detected Patterns guide showing what each rule looks for.
- Fixed ReadTheDocs navigation (added missing api.md, changelog.md, patterns.md).
- Fixed broken emoji encoding in README.md.
- Consolidated changelog files (docs/changelog.md now includes main CHANGELOG.md).

### Compatibility

- Tested against Django 3.2, 4.2, 5.0, 5.1, and 6.0.
- Tested against Python 3.9, 3.10, 3.11, 3.12, and 3.13.

## [0.1.2] - 2026-01-17

### Added

- Downloads badge in README (monthly stats from pepy.tech).
- Support section with sponsor link.
- GitHub FUNDING.yml for sponsor button.

### Changed

- Updated GitHub Actions: checkout v6, codeql-action v4, action-gh-release v2.
- Removed labels from dependabot.yml (labels did not exist in repo).

## [0.1.1] - 2026-01-16

### Added

- Support for Django 6.0 in metadata and testing matrix.

### Fixed

- **Compatibility**: Fixed `CheckConstraint` usage for Django 5.1+ (dynamically using `condition` instead of `check`).

## [0.1.0] - 2026-01-15

### Added

- **Core Analysis Engine**: Static analysis system for Django migrations to detect unsafe operations without database connection.
- **Ruleset**: Implementing 17 safety rules (SM001-SM017):
  - SM001: `not_null_without_default` - Detects adding NOT NULL columns without defaults.
  - SM002-SM003: Unsafe column/table drops.
  - SM010-SM011: PostgreSQL concurrent index and constraint creation.
  - SM012: Enum value addition inside transactions (PostgreSQL).
  - SM007, SM016: Reversibility checks/warnings for RunSQL/RunPython.
- **Reporters**:
  - Console reporter with colorized output and safe fix suggestions.
  - JSON reporter for CI/CD pipeline integration.
  - GitHub Actions reporter for inline PR annotations.
- **Configuration**:
  - `SAFE_MIGRATIONS` Django setting for customizing rules (disable, severity overrides).
  - `check_migrations` management command with filters (`--new-only`, `--app`).
- **Documentation**:
  - Comprehensive documentation site using MkDocs.
  - Comparison Guide vs `django-migration-linter` and `django-strong-migrations`.
  - Security audit and compliance tracking.
- **Testing & Quality**:
  - Docker-based integration testing suite supporting PostgreSQL and MySQL.
  - CI Matrix for Python 3.9-3.13 and Django 3.2-5.1.
  - Type hints (mypy) and linting (ruff/flake8) enforcement.

### Security

- Implemented detailed security documentation regarding `EXTRA_RULES` and dynamic code loading.
- Established security reporting policy.

[Unreleased]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.8.3...HEAD
[0.8.3]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.5.2...v0.6.0
[0.5.2]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/YasserShkeir/django-safe-migrations/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/YasserShkeir/django-safe-migrations/releases/tag/v0.1.0
