# Configuration

Django Safe Migrations can be configured through Django settings, a
`pyproject.toml` section, or command-line options.

## pyproject.toml

As an alternative to the `SAFE_MIGRATIONS` Django setting, you can configure the
linter in `pyproject.toml` — convenient for CLI / pre-commit usage. Keys are the
lower-cased versions of the setting keys; **Django settings take precedence** over
`pyproject.toml` when both are present. Requires Python 3.11+ (`tomllib`) or the
`tomli` package.

```toml
[tool.django_safe_migrations]
disabled_rules = ["SM006", "SM008"]
disabled_categories = ["informational"]
database_vendor = "postgresql"
warnings_as_errors = ["SM002", "SM003"]
```

## Linting at generation time and blocking migrate

- **`makemigrations` linting** — once the app is installed, `makemigrations`
  analyses newly generated migrations and warns about safety issues on stderr
  (stdout keeps Django's own output, so `--scriptable` prints only the new
  file paths). It is warn-only by default; pass `--lint-strict` to fail, or
  `--no-lint` (or `LINT_ON_MAKEMIGRATIONS = False`, below) to skip.
- **`migrate` blocking** — set `BLOCK_UNSAFE = True` (below) to register a Django
  system check that prevents `migrate` from running while a migration that is
  not yet applied has an ERROR-level issue.

## Django Settings

Add a `SAFE_MIGRATIONS` dictionary to your Django settings to customize behavior:

```python
# settings.py
SAFE_MIGRATIONS = {
    # Disable specific rules by ID
    "DISABLED_RULES": ["SM006", "SM008"],

    # Disable entire categories of rules
    "DISABLED_CATEGORIES": ["reversibility"],

    # Enable only specific categories (whitelist mode)
    # "ENABLED_CATEGORIES": ["destructive", "high-risk"],

    # Enable specific rules by ID
    # "ENABLED_RULES": ["SM001"],

    # Override severity levels for specific rules
    "RULE_SEVERITY": {
        "SM002": "INFO",  # Downgrade from WARNING to INFO
    },

    # Apps to exclude from checking (extends defaults)
    "EXCLUDED_APPS": [
        "admin",
        "auth",
        "contenttypes",
        "sessions",
        "messages",
        "staticfiles",
        # Add your own apps to exclude:
        "django_celery_beat",
        "oauth2_provider",
    ],

    # Per-app rule configuration
    "APP_RULES": {
        "legacy_app": {
            "DISABLED_RULES": ["SM001", "SM002"],  # Relax rules for legacy
        },
        "critical_app": {
            "ENABLED_CATEGORIES": ["high-risk"],  # Only check critical rules
        },
    },

    # Fail on warnings (same as --fail-on-warning)
    "FAIL_ON_WARNING": False,
}
```

### `DISABLED_RULES`

List of rule IDs to completely disable. Disabled rules won't be checked at all:

```python
SAFE_MIGRATIONS = {
    "DISABLED_RULES": [
        "SM006",  # Don't warn about column renames
        "SM008",  # Don't warn about data migrations
    ],
}
```

### `DISABLED_CATEGORIES`

Disable entire categories of rules at once. Available categories:

| Category          | Description               | Rules                                                                                                                 |
| ----------------- | ------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `postgresql`      | PostgreSQL-specific rules | SM005, SM010, SM011, SM012, SM013, SM017, SM018, SM021, SM030, SM031, SM034, SM047, SM056                             |
| `mysql`           | MySQL-specific rules      | (none currently)                                                                                                      |
| `sqlite`          | SQLite-specific rules     | (none currently)                                                                                                      |
| `indexes`         | Index-related operations  | SM010, SM011, SM018, SM021, SM030                                                                                     |
| `constraints`     | Constraint operations     | SM009, SM011, SM015, SM017, SM020, SM021, SM040, SM047, SM056                                                         |
| `destructive`     | Destructive operations    | SM002, SM003, SM009, SM048, SM050                                                                                     |
| `relations`       | Relation operations       | SM005, SM023, SM025                                                                                                   |
| `locking`         | Table-locking operations  | SM004, SM005, SM010, SM011, SM013, SM020, SM021, SM030, SM041, SM047, SM054, SM056                                    |
| `data-loss`       | Potential data loss       | SM002, SM003, SM009, SM029, SM040, SM048, SM050                                                                       |
| `reversibility`   | Non-reversible migrations | SM007, SM016, SM017, SM049                                                                                            |
| `data-migrations` | Data migration concerns   | SM007, SM008, SM016, SM017, SM022, SM026, SM037, SM038                                                                |
| `security`        | Security-related rules    | SM024                                                                                                                 |
| `high-risk`       | High-risk operations      | SM001, SM002, SM003, SM010, SM011, SM018, SM020, SM021, SM024, SM027, SM030, SM040, SM042, SM049, SM050               |
| `informational`   | Info-level warnings       | SM006, SM014, SM019, SM023, SM031, SM032, SM034, SM035, SM036                                                         |
| `naming`          | Naming convention rules   | SM019                                                                                                                 |
| `schema-changes`  | Schema modification rules | SM001, SM002, SM003, SM004, SM006, SM013, SM014, SM020, SM021, SM023, SM027, SM028, SM029, SM033, SM038, SM041, SM042 |
| `performance`     | Performance concerns      | SM022, SM025, SM026, SM028, SM033, SM041, SM054                                                                       |

```python
SAFE_MIGRATIONS = {
    "DISABLED_CATEGORIES": [
        "reversibility",    # Don't check for reversible migrations
        "informational",    # Suppress info-level warnings
    ],
}
```

### `ENABLED_CATEGORIES`

When set, enables **whitelist mode** — only rules in the specified categories will run:

```python
SAFE_MIGRATIONS = {
    # Only check high-risk and destructive operations
    "ENABLED_CATEGORIES": ["high-risk", "destructive"],
}
```

!!! note
    If both `ENABLED_CATEGORIES` and `DISABLED_CATEGORIES` are set,
    `ENABLED_CATEGORIES` is applied first (whitelist), then
    `DISABLED_CATEGORIES` removes rules from that set.

### `ENABLED_RULES`

When set, enables **whitelist mode**: only the listed rules run. Useful for
switching checks on one at a time in an existing project:

```python
SAFE_MIGRATIONS = {
    # Only check NOT NULL columns without a default and dropped columns
    "ENABLED_RULES": ["SM001", "SM002"],
}
```

- It covers every rule, including the `RV0xx` rollback rules
  (`--check-reverse`) and custom rules from `EXTRA_RULES`: a rule that is not
  listed does not run.
- `DISABLED_RULES`, `DISABLED_CATEGORIES` and `ENABLED_CATEGORIES` still
  apply on top, so a rule that is listed but also disabled does not run.
- An empty list (the default) means every rule runs.
- It is a global setting; it is not read from `APP_RULES`.
- An unknown rule ID (a typo such as `"SM01"`) is reported by the
  configuration check, because it would otherwise silently match nothing.

### `RULE_SEVERITY`

Override the severity level for specific rules. Valid values are `"ERROR"`, `"WARNING"`, and `"INFO"`:

```python
SAFE_MIGRATIONS = {
    "RULE_SEVERITY": {
        "SM002": "INFO",     # Downgrade drop column from WARNING to INFO
        "SM006": "WARNING",  # Upgrade rename column from INFO to WARNING
    },
}
```

### `EXCLUDED_APPS`

List of Django app labels to skip when checking migrations. Django's own
`django.contrib.*` apps are skipped too, listed or not: by `check_migrations`
(unless you pass `--include-django-apps` or name the app on the command line),
by the `BLOCK_UNSAFE` check, and by `MigrationAnalyzer.analyze_all()` and
`analyze_new_migrations()` when they get no `exclude_apps`:

```python
SAFE_MIGRATIONS = {
    "EXCLUDED_APPS": [
        "admin",
        "auth",
        "contenttypes",
        "sessions",
        "messages",
        "staticfiles",
        # Third-party apps you don't control:
        "django_celery_beat",
        "allauth",
    ],
}
```

### `FAIL_ON_WARNING`

If `True`, warnings will cause a non-zero exit code (same as `--fail-on-warning`):

```python
SAFE_MIGRATIONS = {
    "FAIL_ON_WARNING": True,
}
```

### `WARNINGS_AS_ERRORS`

Promote specific warning-level rules to build failures (more granular than
`FAIL_ON_WARNING`). A warning from one of these rules causes a non-zero exit:

```python
SAFE_MIGRATIONS = {
    "WARNINGS_AS_ERRORS": ["SM002", "SM003"],
}
```

### `DATABASE_VENDOR`

Override the auto-detected database vendor used for rule analysis — useful when
you develop on SQLite but deploy to PostgreSQL. Accepts `postgresql`, `mysql`,
or `sqlite`:

```python
SAFE_MIGRATIONS = {
    "DATABASE_VENDOR": "postgresql",
}
```

### `BLOCK_UNSAFE`

When `True`, an opt-in Django system check makes `migrate` refuse to run while
a migration that is not yet applied to the target database has an ERROR-level
issue. Disabled by default:

```python
SAFE_MIGRATIONS = {
    "BLOCK_UNSAFE": True,
}
```

- Only migrations missing from the database's `django_migrations` table are
  analysed, so issues in migrations that already ran never block.
- The check runs only for commands that name a database: `migrate` (its
  `--database`, default `default`) and `check --database <alias>`. `runserver`,
  `makemigrations`, `check_migrations`, `createsuperuser` and other commands
  are not blocked. `migrate --skip-checks` bypasses it.
- `EXCLUDED_APPS`, `DISABLED_RULES`, severity overrides and inline suppression
  comments apply as in `check_migrations`.
- On a fresh database every migration is unapplied; list known issues in a
  baseline (below) so they do not block it.

### `LINT_ON_MAKEMIGRATIONS`

Set to `False` to stop `makemigrations` linting the migrations it creates (the
same as passing `--no-lint` every time). `--lint-strict` still lints. Default
`True`:

```python
SAFE_MIGRATIONS = {
    "LINT_ON_MAKEMIGRATIONS": False,
}
```

### `BASELINE`

Path to a baseline file (written by `check_migrations --generate-baseline`).
Issues listed in it do not block `migrate` under `BLOCK_UNSAFE`. A file that
cannot be read is logged and ignored, so the check keeps blocking. It does not
change `check_migrations`, which takes `--baseline`:

```python
SAFE_MIGRATIONS = {
    "BLOCK_UNSAFE": True,
    "BASELINE": ".migration-baseline.json",
}
```

### `APP_RULES`

Configure rules on a per-app basis. Each app can have its own `DISABLED_RULES`, `DISABLED_CATEGORIES`, `ENABLED_CATEGORIES`, and `RULE_SEVERITY`:

```python
SAFE_MIGRATIONS = {
    "APP_RULES": {
        # Legacy app with relaxed rules
        "legacy_app": {
            "DISABLED_RULES": ["SM001", "SM002"],
            "RULE_SEVERITY": {"SM004": "INFO"},
        },
        # Critical app with strict rules
        "payments": {
            "ENABLED_CATEGORIES": ["high-risk", "destructive"],
        },
        # Third-party integration with category disabled
        "webhooks": {
            "DISABLED_CATEGORIES": ["indexes"],
        },
    },
}
```

**How app and global settings combine.** For a migration in an app, a rule
runs only if every setting lets it: the app's `DISABLED_RULES`,
`DISABLED_CATEGORIES` and `ENABLED_CATEGORIES`, and the global
`ENABLED_RULES`, `DISABLED_RULES`, `DISABLED_CATEGORIES` and
`ENABLED_CATEGORIES`. App settings can only switch more rules off for that
app; they cannot switch back on a rule the global settings switch off. An empty
app `ENABLED_CATEGORIES` adds no filtering, so the global one still applies.
`RULE_SEVERITY` is the exception: an app's value replaces the global one for
that app.

So put a restriction that only some apps need under those apps, not globally:

```python
SAFE_MIGRATIONS = {
    "APP_RULES": {
        # Only the high-risk rules for this app; every rule for the others
        "legacy_app": {
            "ENABLED_CATEGORIES": ["high-risk"],
        },
    },
}
```

______________________________________________________________________

## Inline Suppression Comments

You can suppress specific rules on a per-operation basis using inline comments in your migration files.

### Syntax

```python
# safe-migrations: ignore SM001
# safe-migrations: ignore SM001, SM002
# safe-migrations: ignore SM001 SM002
# safe-migrations: ignore SM001 -- reason for suppression
# safe-migrations: ignore all
# safe-migrations: ignore RV001 -- rollback reviewed (see --check-reverse)
# safe-migrations: ignore MY001 -- a custom rule from EXTRA_RULES
```

A rule ID is letters followed by three digits (`SM001`, `RV001`, or a custom
rule's ID such as `MY001`). Separate several IDs with commas or spaces. The
comment must consist of the directive only: put any explanation after `--`.

### Usage

Place the suppression comment on its own line directly above the operation, or
at the end of the operation's first line:

```python
operations = [
    # safe-migrations: ignore SM001 -- adding nullable first, will add NOT NULL later
    migrations.AddField(
        model_name='user',
        name='email',
        field=models.CharField(max_length=255, null=True),
    ),

    # safe-migrations: ignore SM002, SM003 -- intentional cleanup, field unused
    migrations.RemoveField(
        model_name='user',
        name='legacy_field',
    ),

    migrations.AddIndex(  # safe-migrations: ignore SM010 -- small table
        model_name='setting',
        index=models.Index(fields=['key'], name='setting_key_idx'),
    ),
]
```

A directive covers exactly **one** operation:

- a comment at the end of an operation's first line covers that operation only;
- a comment on its own line covers the next operation, as long as only blank
  lines and comments lie between them (several directives can be stacked above
  one operation).

A directive anywhere else (for example inside an operation's arguments) covers
nothing, and a warning names its line.

```python
operations = [
    migrations.AddField("item", "a", models.CharField(max_length=5)),  # safe-migrations: ignore SM001
    migrations.AddField("item", "b", models.CharField(max_length=5)),  # still checked
]
```

### Ignore All Rules

To suppress all rules for an operation:

```python
# safe-migrations: ignore all -- this migration has been reviewed
migrations.RunSQL(
    sql='...',
    reverse_sql='...',
)
```

### Migration-Level Suppression

Use `ignore-migration` when a rule should be suppressed for the whole migration:

```python
# safe-migrations: ignore-migration SM038 -- schema and data are intentionally coupled

operations = [
    # safe-migrations: ignore SM001 -- safe because table is empty
    migrations.AddField(
        model_name='user',
        name='email',
        field=models.CharField(max_length=255),
    ),
]
```

This is useful for migration-level rules such as `SM038`, while keeping other
rules suppressible per operation. Prefer specific rule IDs over
`ignore-migration all`.

`ignore all` and `ignore-migration all` mean *all rules*, including the `RV0xx`
reverse-safety family reported by `--check-reverse`. Individual `RV0xx` rules
can also be named, e.g. `# safe-migrations: ignore RV001 -- column is unused`.

### Malformed Directives

A comment that starts with `# safe-migrations:` but does not match the syntax
suppresses **nothing** and is logged as a warning naming the file and line.
This catches typos that would otherwise silently disable, or silently fail to
disable, a check:

```text
myapp/migrations/0007_x.py:12: malformed safe-migrations directive '# safe-migrations: ignore SM0010' suppresses nothing. ...
```

Examples of malformed directives: `ignore SM0010`, `ignore SM001SM002`,
`ignore-migrations SM038`, `ignore allowed-by-reviewer`, and
`ignore SM001 reviewed by DBA` (write `ignore SM001 -- reviewed by DBA`). A
well-formed directive naming an ID that no rule has (`ignore SM999`) is warned
about as an unknown rule and suppresses nothing.

!!! note "Transition until 0.9.0"
    Directives the 0.7 reader accepted keep working in 0.8 with a warning: a
    directive still silences the operations starting on its own line and the
    two lines below it, and text after the rule IDs without `--` is ignored
    (`ignore SM001 reviewed by DBA` still means `ignore SM001`). The warning
    names the directive, the operation and the corrected form. From 0.9.0 only
    the rules above apply. `ignore SM0010` never counts as `ignore SM001`.

### Where a Directive Counts

A directive is honoured only when it is a **real Python comment** whose text
**starts** with the directive. This matters most for `ignore-migration`, which
covers the whole file: an accidental match would turn the entire migration into
a blind spot.

None of the following suppress anything:

```python
"""Reviewer notes.

We decided NOT to use
# safe-migrations: ignore-migration all
because it hides every check in this file.
"""

# # safe-migrations: ignore-migration all   <- commented out, stays off
# never write `# safe-migrations: ignore-migration all` in this repo

migrations.RunSQL(sql="UPDATE t SET x = 1 -- # safe-migrations: ignore all")
```

Migration files are tokenised, so the phrase is ignored inside docstrings and
string literals. A file that cannot be tokenised (syntax error) degrades to an
anchored line scan rather than failing the run.

### Suppression Reporting

Every check a directive silences is reported on **stderr**, so a clean run can
never be confused with a silently skipped one. Each line names the directive's
file, line, rule and scope, the operation it silenced (for an `ignore`
directive that is not on the operation's own line), and the reason when one is
given. A suppressed rule is skipped rather than run, so the report counts
*checks that did not run*, not confirmed findings. A directive that names rules
gets one line per named rule; `ignore all` / `ignore-migration all` gets a
single `all` line:

```text
Suppressed 2 check(s) via inline comments:
  myapp/migrations/0007_backfill.py (myapp/0007_backfill):5 SM038 [migration] -- reviewed by DBA
  myapp/migrations/0007_backfill.py (myapp/0007_backfill):17 SM007 [operation] (operation on line 18) -- idempotent
```

stderr is used so the report never corrupts machine-readable stdout
(`--format=json`, `--format=sarif`, …) while remaining visible in CI logs.

Note that migrations containing suppression comments are never served from the
`--cache`, so the report is complete on every run.

### Best Practices

1. **Always include a reason** — Future developers (including yourself) will want to know why:

   ```python
   # safe-migrations: ignore SM002 -- field removed from code in previous deploy
   ```

2. **Be specific** — Only suppress the rules that apply:

   ```python
   # Good - specific
   # safe-migrations: ignore SM001

   # Avoid - too broad
   # safe-migrations: ignore all
   ```

3. **Keep suppressions minimal** — If you're suppressing many rules, consider if the migration is actually safe.

4. **Document in PR** — When adding suppressions, explain in your PR description why it's safe.

______________________________________________________________________

## Command Options

### `--format`

Choose the output format:

```bash
# Console output with colors (default)
python manage.py check_migrations --format=console

# JSON output for parsing
python manage.py check_migrations --format=json

# GitHub Actions annotations
python manage.py check_migrations --format=github

# GitLab Code Quality format
python manage.py check_migrations --format=gitlab

# SARIF for GitHub Code Scanning
python manage.py check_migrations --format=sarif
```

### `--fail-on-warning`

By default, only ERROR severity issues cause a non-zero exit code. Use this to also fail on warnings:

```bash
python manage.py check_migrations --fail-on-warning
```

### `--warnings-as-errors`

Fail only on warnings from specific rules (comma-separated), instead of all
warnings:

```bash
python manage.py check_migrations --warnings-as-errors=SM002,SM003
```

### `--database-vendor`

Analyze as if running against a specific database, regardless of the configured
one (e.g. develop on SQLite, lint for PostgreSQL):

```bash
python manage.py check_migrations --database-vendor=postgresql
```

### `--new-only`

Only check migrations that haven't been applied yet:

```bash
python manage.py check_migrations --new-only
```

This is useful in CI to only check new migrations in a PR.

### `--no-suggestions`

Hide the fix suggestions in output:

```bash
python manage.py check_migrations --no-suggestions
```

### `--output` / `-o`

Write the report to a file instead of stdout:

```bash
python manage.py check_migrations --format=json --output report.json
python manage.py check_migrations --format=sarif -o results.sarif
```

### `--exclude-apps`

Exclude specific apps from checking:

```bash
python manage.py check_migrations --exclude-apps legacy_app other_app
```

### `--include-django-apps`

By default, `check_migrations` leaves out every installed Django app
(`django.contrib.*`: auth, admin, sites, ...). Include them with the flag
below. It also overrides their listing in `EXCLUDED_APPS` (whose default names
them), but not `--exclude-apps`. It changes only this command: the
`BLOCK_UNSAFE` check always skips Django's apps.

```bash
python manage.py check_migrations --include-django-apps
```

An app named on the command line, such as `check_migrations sites`, is checked
even without the flag, unless `EXCLUDED_APPS` or `--exclude-apps` lists it.

### `--diff`

Only check migrations that have changed since a base branch:

```bash
# Diff against main (default)
python manage.py check_migrations --diff

# Diff against a specific branch
python manage.py check_migrations --diff develop
```

`--diff` compares against your **working tree**, so it also includes uncommitted
migration edits and new migration files that are not yet added to git. Untracked
files ignored by `.gitignore`, or under a `site-packages` or `dist-packages`
directory (a virtualenv inside the repository), are left out.

### `--since-commit`

Only check migrations changed in the **committed range** `COMMIT..HEAD`. Unlike
`--diff`, uncommitted working-tree edits are ignored, which makes it suited to
incremental CI ("lint only what was committed since the last green build"):

```bash
# Check everything committed since the last successful pipeline SHA
python manage.py check_migrations --since-commit "$LAST_GREEN_SHA"

# Check what this branch added on top of main (committed only)
python manage.py check_migrations --since-commit origin/main
```

`--diff` and `--since-commit` are mutually exclusive; passing both exits with
code 2.

### `--cache` / `--cache-file`

Cache analysis results so unchanged migrations are not re-analysed on the next
run. This is useful for pre-commit hooks and CI steps that run repeatedly:

```bash
# Use the default cache file (.dsm_cache.json in the working directory)
python manage.py check_migrations --cache

# Use a custom cache location (implies --cache)
python manage.py check_migrations --cache-file .cache/dsm.json
```

How it stays correct:

- Each migration's cache entry is keyed on a content hash that combines the
  migration's own file **and the files of its transitive dependencies**, so a
  change to an ancestor migration (which can change before-state resolution)
  invalidates the entry.
- The whole cache is namespaced by a *fingerprint* of the package version, the
  active rule IDs, the database vendor, the Django version, `USE_TZ` and the
  resolved configuration. Any change to these discards the entire cache, so an
  upgrade or config change never serves stale results.

The cache is **opt-in** and best-effort: an unreadable or corrupt cache file is
ignored rather than failing the run. The cache file is safe to delete at any
time and should usually be added to `.gitignore`.

### `--check-reverse`

Also analyse each migration's **rollback** path. A migration can be perfectly
reversible yet have a backwards path that is destructive in production —
rolling back an additive migration runs the destructive inverse:

```bash
python manage.py check_migrations --check-reverse
```

This emits issues in the `RV0xx` family (separate from the forward `SM0xx`
rules, and only when the flag is given):

| Rule  | Forward op      | Rollback runs     | Severity |
| ----- | --------------- | ----------------- | -------- |
| RV001 | `AddField`      | `DROP COLUMN`     | WARNING  |
| RV002 | `CreateModel`   | `DROP TABLE`      | WARNING  |
| RV003 | `AddIndex`      | `DROP INDEX`      | INFO     |
| RV004 | `AddConstraint` | `DROP CONSTRAINT` | INFO     |

`DISABLED_RULES` (global or in `APP_RULES`) turns individual `RV0xx` rules off.
They belong to no category, so category settings do not affect them, and
`RULE_SEVERITY` cannot change their severity yet.

This is distinct from `SM007` / `SM016`, which flag `RunSQL` / `RunPython` that
cannot be reversed *at all*. Operations whose reverse would need to reconstruct
lost state (`RemoveField`, `DeleteModel`, `AlterField`) are intentionally out of
scope to avoid guessing.

### `--classify-phase`

Classify each migration into a deployment **phase** to help order
expand–contract (blue-green / rolling) deploys, then exit. No safety analysis is
run and the exit code is always `0`:

```bash
python manage.py check_migrations --classify-phase
python manage.py check_migrations --classify-phase --format=json
```

| Phase      | Operations                                             | Deploy…             |
| ---------- | ------------------------------------------------------ | ------------------- |
| `expand`   | `AddField`, `CreateModel`, `AddIndex`, `AddConstraint` | before the new code |
| `contract` | `RemoveField`, `DeleteModel`, `Rename*`, `AlterField`  | after the new code  |
| `data`     | `RunPython`, `RunSQL`                                  | per data plan       |
| `mixed`    | more than one of the above                             | split it first      |
| `empty`    | only Python-only changes (e.g. `AlterModelOptions`)    | anytime             |

`--classify-phase` honours app-label arguments and `--exclude-apps`. The phase
of an in-place `AlterField` is heuristic — it is reported as `contract` (the
conservative "deploy after code" choice).

### `--baseline`

Exclude issues that are present in a baseline file:

```bash
python manage.py check_migrations --baseline .migration-baseline.json
```

### `--generate-baseline`

Generate a baseline file from current issues and exit:

```bash
python manage.py check_migrations --generate-baseline .migration-baseline.json
```

This is useful for adopting django-safe-migrations incrementally on an existing project.

### `--interactive`

Interactively review each issue with options to keep, skip, show fix, or quit:

```bash
python manage.py check_migrations --interactive
```

### `--verbose`

Show progress information during analysis:

```bash
python manage.py check_migrations --verbose
```

### `--watch`

Watch migration files for changes and re-run analysis automatically. Each run
uses the other options given (app labels, `--format`, `--output`,
`--check-reverse`, `--exclude-apps`, ...); a run that finds errors does not
stop watching:

```bash
python manage.py check_migrations --watch
python manage.py check_migrations myapp --watch --check-reverse
```

Requires the `watchdog` package: `pip install django-safe-migrations[watch]`

### `--list-rules`

List all available rules and exit:

```bash
python manage.py check_migrations --list-rules
python manage.py check_migrations --list-rules --format=json
```

## Exit Codes

| Code | Meaning                                          |
| ---- | ------------------------------------------------ |
| 0    | No issues found (or only INFO)                   |
| 1    | ERROR found, or WARNING with `--fail-on-warning` |

## Programmatic Usage

```python
from django_safe_migrations import MigrationAnalyzer
from django_safe_migrations.rules.base import Severity

analyzer = MigrationAnalyzer()

# Analyze all migrations
issues = analyzer.analyze_all()

# Filter by severity
errors = [i for i in issues if i.severity == Severity.ERROR]
warnings = [i for i in issues if i.severity == Severity.WARNING]

# Get summary
summary = analyzer.get_summary(issues)
print(f"Total: {summary['total']}")
print(f"Errors: {summary['by_severity']['error']}")
```

## Custom Rules

You can provide your own rules:

```python
from django_safe_migrations import MigrationAnalyzer
from django_safe_migrations.rules.base import BaseRule, Issue, Severity

class MyCustomRule(BaseRule):
    rule_id = "CUSTOM001"
    severity = Severity.WARNING
    description = "My custom rule"

    def check(self, operation, migration, **kwargs):
        # Your logic here
        return None  # or return Issue(...)

# Use custom rules
analyzer = MigrationAnalyzer(rules=[MyCustomRule()])
issues = analyzer.analyze_all()
```

### `EXTRA_RULES` Configuration

You can register custom rules via Django settings using dotted import paths:

```python
# settings.py
SAFE_MIGRATIONS = {
    "EXTRA_RULES": [
        "myapp.migrations.rules.NoDropColumnRule",
        "myapp.migrations.rules.RequireReviewRule",
    ],
}
```

Each path must be a fully qualified dotted path to a class that extends `BaseRule`.

#### Security Considerations

> **Important:** The `EXTRA_RULES` setting uses dynamic imports via `importlib.import_module()`.

**Risk Assessment:**

| Aspect        | Status   | Notes                             |
| ------------- | -------- | --------------------------------- |
| Risk Level    | LOW      | Settings are developer-controlled |
| Attack Vector | None     | No user input reaches this code   |
| Mitigation    | Built-in | Only trusted code in settings.py  |

**Best Practices:**

1. **Only use trusted paths** - The import paths in `EXTRA_RULES` will be dynamically imported and executed. Only add paths to code you control.

2. **Review third-party rules** - If using rules from external packages, review the source code before adding them.

3. **Don't use user input** - Never construct `EXTRA_RULES` paths from user-supplied data:

   ```python
   # NEVER DO THIS
   SAFE_MIGRATIONS = {
       "EXTRA_RULES": [os.environ.get("CUSTOM_RULE")],  # Dangerous!
   }

   # SAFE - hardcoded paths only
   SAFE_MIGRATIONS = {
       "EXTRA_RULES": ["myapp.rules.MyRule"],
   }
   ```

4. **Validate in CI** - If you accept rule configurations in CI, validate paths against an allowlist:

   ```python
   ALLOWED_RULES = {
       "myapp.rules.StrictMode",
       "myapp.rules.RequireTests",
   }

   # Validate before use
   for rule_path in extra_rules:
       if rule_path not in ALLOWED_RULES:
           raise ValueError(f"Untrusted rule: {rule_path}")
   ```

**Why This is Safe:**

- Django settings files (`settings.py`) are Python code that runs with full privileges
- Any code in settings can already execute arbitrary Python
- `EXTRA_RULES` doesn't introduce new attack surface - it's equivalent to a regular `import` statement
- The setting is never exposed to end users or HTTP requests
