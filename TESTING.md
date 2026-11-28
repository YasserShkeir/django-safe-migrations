# Testing django-safe-migrations

This page says how to run the checks. The files it names are the source of
truth; read them for the details instead of copies here.

## Quick start

```bash
pip install -e ".[dev]"
pre-commit install

pytest                      # full suite on SQLite (settings: tests/test_project/settings.py)
pytest tests/unit/rules -q  # one area
pytest --cov=django_safe_migrations --cov-report=term-missing
pre-commit run --all-files  # black, isort, flake8, bandit, mypy, markdown
```

pytest options and markers live in `pyproject.toml` under
`[tool.pytest.ini_options]`; coverage settings under `[tool.coverage.*]`.

## Layout

| Path                                     | What it holds                                                           |
| ---------------------------------------- | ----------------------------------------------------------------------- |
| `tests/unit/`                            | One test module per package module; `tests/unit/rules/` per rule family |
| `tests/integration/`                     | End-to-end runs of `check_migrations` against the fixture project       |
| `tests/test_project/testapp/migrations/` | Fixture migrations, roughly one per rule                                |
| `tests/test_project/safeapp/`            | An app with only safe migrations                                        |
| `tests/conftest.py`                      | Shared fixtures and the `postgres` / `mysql` marker skips               |
| `tests/settings/`                        | Settings modules for PostgreSQL and MySQL runs                          |

Most rules are static: they inspect migration operations and never touch a
database. Vendor-specific rules can be tested on SQLite by passing
`database_vendor="postgresql"` (or `--database-vendor` on the command line).
Tests marked `@pytest.mark.postgres` / `@pytest.mark.mysql` are skipped unless
the active database matches.

## Other databases

```bash
# PostgreSQL / MySQL, using your own server
DJANGO_SETTINGS_MODULE=tests.settings.postgres pytest
DJANGO_SETTINGS_MODULE=tests.settings.mysql pytest
```

The connection settings are read from the environment; see
`tests/settings/postgres.py` and `tests/settings/mysql.py` for the variable
names and defaults. `docker-compose.test.yml` starts matching database
containers and test runners (`docker compose -f docker-compose.test.yml up test-py312 --build`, then `down -v`).

## Python and Django versions

CI (`.github/workflows/ci.yml`) is the authoritative matrix: every supported
Python × Django pair runs the suite on each pull request. `tox.ini` offers a
local subset (`tox -e py312-django42`).

## Writing tests

- Add a fixture migration under `tests/test_project/testapp/migrations/` when a
  rule needs an end-to-end case, and assert on the rule ID in the integration
  tests rather than on message wording.
- For a rule unit test, build the operation in the test and call
  `rule.check(operation, migration, db_vendor=...)`; cover both a firing and a
  silent case.
- Use `monkeypatch` or `override_settings` for settings and environment
  variables so nothing leaks between tests.
