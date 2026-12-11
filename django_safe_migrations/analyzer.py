"""Core migration analyzer."""

from __future__ import annotations

import hashlib
import logging
import sys
from typing import TYPE_CHECKING, Any, Optional

from django_safe_migrations.conf import (
    get_app_config,
    get_disabled_rules,
    get_enabled_rules,
    get_excluded_apps,
    get_rule_severity_for_app,
    is_rule_enabled_for_app,
)
from django_safe_migrations.rules import get_all_rules
from django_safe_migrations.rules.base import BaseRule, Issue

# ``is_operation_suppressed`` is unused here but stays importable from this
# module, as in 0.7.1 (it is deprecated and warns when called).
from django_safe_migrations.suppression import (  # noqa: F401
    Suppression,
    SuppressionRecord,
    SuppressionScope,
    find_migration_suppression,
    find_suppression,
    get_suppressions_for_migration,
    is_operation_suppressed,
)
from django_safe_migrations.utils import (
    get_db_vendor,
    get_migration_file_path,
    get_operation_line_number,
    resolve_field_before_operation,
)

if TYPE_CHECKING:
    from django.db.migrations import Migration

logger = logging.getLogger("django_safe_migrations")

#: Rules about rows already in a table, or about locks held on a table in use
#: while it is scanned or rewritten. They are skipped for an operation on a
#: model created earlier in the same migration: that table is new and empty.
NEW_TABLE_EXEMPT_RULES = frozenset(
    {
        "SM001",  # NOT NULL without default: existing rows have no value
        "SM004",  # column type change: rewrites existing rows under a lock
        "SM005",  # foreign key: validates existing rows
        "SM009",  # unique constraint: scans existing rows
        "SM010",  # index without CONCURRENTLY: blocks writes while built
        "SM011",  # unique constraint on PostgreSQL: same, plus validation
        "SM013",  # shorter VARCHAR: rewrites existing rows
        "SM017",  # check constraint: validates existing rows
        "SM020",  # NULL to NOT NULL: existing rows may hold NULL
        "SM021",  # unique=True via AlterField: index build lock
        "SM022",  # slow callable default: evaluated for the backfill
        "SM030",  # index removal without CONCURRENTLY: table lock
        "SM033",  # NOT NULL with a default: rewrites existing rows
        "SM040",  # unique field with callable default: one value for all rows
        "SM041",  # stored GeneratedField: computed for every existing row
        "SM056",  # exclusion constraint: scans existing rows
    }
)


class MigrationAnalyzer:
    """Analyzes Django migrations for unsafe operations.

    The analyzer checks migrations against a set of rules and returns
    any issues found. It can analyze individual migrations, all migrations
    for an app, or all migrations in the project.

    Configuration can be provided via Django settings::

        SAFE_MIGRATIONS = {
            "DISABLED_RULES": ["SM006", "SM008"],
            "RULE_SEVERITY": {"SM002": "INFO"},
            "EXCLUDED_APPS": ["myapp"],
        }

    Example:
        >>> analyzer = MigrationAnalyzer()
        >>> issues = analyzer.analyze_all()
        >>> for issue in issues:
        ...     print(issue)
    """

    def __init__(
        self,
        rules: Optional[list[BaseRule]] = None,
        db_vendor: Optional[str] = None,
        disabled_rules: Optional[list[str]] = None,
        verbose: bool = False,
        cache: Optional[Any] = None,
        check_reverse: bool = False,
    ):
        """Initialize the analyzer.

        Args:
            rules: List of rules to check. If None, all rules for the
                   database vendor will be used.
            db_vendor: Database vendor (e.g., 'postgresql'). If None,
                       it will be detected from Django settings.
            disabled_rules: List of rule IDs to disable. If None, uses
                           SAFE_MIGRATIONS["DISABLED_RULES"] from settings.
            verbose: If True, print progress information to stderr.
            cache: Optional ``AnalysisCache``. When set, each migration's
                   issues are served from / stored to the cache keyed on a
                   dependency-aware content hash.
            check_reverse: If True, also analyse each migration's rollback
                   path for destructive operations (RV0xx issues).
        """
        self.db_vendor = db_vendor or get_db_vendor()
        self._disabled_rules = disabled_rules
        self.verbose = verbose
        self.cache = cache
        self.check_reverse = check_reverse
        # Every check an inline suppression comment silenced during this run.
        # Reported by the CLI / management command so a clean run can never be
        # confused with a silently skipped one. ``_suppression_keys`` collapses
        # the repeats a whole-file directive would otherwise produce (once per
        # rule per operation).
        self.suppression_records: list[SuppressionRecord] = []
        self._suppression_keys: set[tuple[str, str, int, str, int]] = set()
        # Memoise per-file SHA-256 so each migration file is hashed once per run
        # even though it appears in many migrations' dependency closures.
        self._file_hash_memo: dict[str, str] = {}
        self.rules = rules or get_all_rules(self.db_vendor)
        logger.debug(
            "Initialized analyzer: db_vendor=%s, rules=%d, disabled_rules=%s",
            self.db_vendor,
            len(self.rules),
            self._disabled_rules,
        )

    def _is_rule_enabled(self, rule_id: str, app_label: Optional[str] = None) -> bool:
        """Check if a rule is enabled.

        Checks individual rule disables, category-based disables, and
        per-app configuration.

        Args:
            rule_id: The rule ID to check.
            app_label: Optional app label for per-app configuration.

        Returns:
            True if the rule should run, False if it should be skipped.
        """
        # If explicit disabled_rules list provided to constructor, use that
        if self._disabled_rules is not None:
            return rule_id not in self._disabled_rules
        # Otherwise, use full configuration (individual + category + per-app)
        return is_rule_enabled_for_app(rule_id, app_label)

    def _is_reverse_rule_disabled(self, rule_id: str, app_label: Optional[str]) -> bool:
        """Return True if an RV rule is switched off by the settings.

        RV rules honour ENABLED_RULES and the global and per-app
        DISABLED_RULES (and the analyzer's ``disabled_rules``), not
        categories: they belong to none, so ENABLED_CATEGORIES would
        otherwise switch them all off.

        Args:
            rule_id: An ``RV0xx`` rule ID.
            app_label: The migration's app.
        """
        if self._disabled_rules is not None:
            return rule_id in self._disabled_rules
        enabled = get_enabled_rules()
        if enabled and rule_id not in enabled:
            return True
        app_disabled = (
            get_app_config(app_label).get("DISABLED_RULES") or [] if app_label else []
        )
        return rule_id in (get_disabled_rules() or []) or rule_id in app_disabled

    def _record_suppression(
        self,
        rule_id: str,
        suppression: Suppression,
        file_path: Optional[str],
        app_label: Optional[str],
        migration_name: Optional[str],
        operation_line: Optional[int] = None,
    ) -> None:
        """Record that an inline comment silenced a check.

        The rule is *not* run when it is suppressed, so this records the check
        that was skipped rather than a confirmed finding. A blanket ``all``
        directive is recorded once under the label ``all`` instead of once per
        rule in the suite, which would bury the report in noise.

        Args:
            rule_id: The rule that was not run.
            suppression: The directive that silenced it.
            file_path: The migration file.
            app_label: The app label.
            migration_name: The migration name.
            operation_line: First line of the operation that was not checked,
                for an operation-scoped directive.
        """
        record = SuppressionRecord(
            rule_id=suppression.report_rule_id(rule_id),
            scope=suppression.scope,
            line_number=suppression.line_number,
            reason=suppression.reason,
            file_path=file_path,
            app_label=app_label,
            migration_name=migration_name,
            operation_line=(
                operation_line
                if suppression.scope is SuppressionScope.OPERATION
                else None
            ),
        )
        key = record._key()
        if key in self._suppression_keys:
            return
        self._suppression_keys.add(key)
        logger.debug(
            "Suppressed %s in %s.%s via %s directive on line %d",
            record.rule_id,
            app_label,
            migration_name,
            suppression.scope.value,
            suppression.line_number,
        )
        self.suppression_records.append(record)

    def analyze_migration(
        self,
        migration: Migration,
        app_label: Optional[str] = None,
        migration_name: Optional[str] = None,
        loader: Optional[Any] = None,
    ) -> list[Issue]:
        """Analyze a single migration for issues.

        Args:
            migration: The Django migration to analyze.
            app_label: Optional app label override.
            migration_name: Optional migration name override.
            loader: Optional pre-built ``MigrationLoader`` reused for old-field
                    state resolution. Avoids rebuilding the loader (which reads
                    every migration on disk) for each operation.

        Returns:
            A list of Issue objects found in the migration.
        """
        issues: list[Issue] = []

        # Get metadata
        file_path = get_migration_file_path(migration)
        if app_label is None:
            app_label = getattr(migration, "app_label", None)
        if migration_name is None:
            migration_name = getattr(migration, "name", None)

        # Pre-parse suppression comments for efficiency. Done before the cache
        # lookup so a cache hit cannot hide the suppression report.
        suppressions = get_suppressions_for_migration(migration)

        # Cache lookup: serve unchanged migrations from the cache. The content
        # hash covers this migration's file and its transitive dependencies, so
        # changes to ancestor migrations (which feed before-state resolution)
        # correctly invalidate the entry.
        #
        # Migrations carrying suppression comments are never served from (nor
        # written to) the cache: their issues are only meaningful alongside the
        # record of what was silenced, and that record is not cached.
        cache_key: Optional[str] = None
        content_hash: Optional[str] = None
        if self.cache is not None and not suppressions and app_label and migration_name:
            content_hash = self._migration_content_hash(
                migration, app_label, migration_name, loader
            )
            if content_hash is not None:
                cache_key = f"{app_label}:{migration_name}"
                cached: Optional[list[Issue]] = self.cache.get(cache_key, content_hash)
                if cached is not None:
                    logger.debug("Cache hit for %s", cache_key)
                    return cached

        operations = getattr(migration, "operations", [])
        logger.debug(
            "Analyzing migration: %s.%s (%d operations)",
            app_label,
            migration_name,
            len(operations),
        )

        from django.db import migrations as mig_module

        # Models whose table this migration has created so far.
        created_models: set[str] = set()

        for idx, operation in enumerate(operations):
            # Get operation line number for suppression checking
            operation_line = get_operation_line_number(migration, idx)

            # Recurse into SeparateDatabaseAndState so unsafe database
            # operations hidden inside the wrapper are still analyzed.
            checked = [operation]
            if isinstance(operation, mig_module.SeparateDatabaseAndState):
                checked.extend(operation.database_operations or [])
            for checked_op in checked:
                self._check_operation(
                    operation=checked_op,
                    operation_index=idx,
                    operation_line=operation_line,
                    migration=migration,
                    app_label=app_label,
                    migration_name=migration_name,
                    file_path=file_path,
                    suppressions=suppressions,
                    loader=loader,
                    issues=issues,
                    created_models=created_models,
                )
                if isinstance(checked_op, mig_module.CreateModel):
                    created_models.add(checked_op.name_lower)

        # Migration-level rules: run once per migration over all operations.
        for rule in self.rules:
            if not self._is_rule_enabled(rule.rule_id, app_label):
                continue
            if not rule.applies_to_db(self.db_vendor):
                continue
            if not rule.applies_to_django():
                continue

            # A suppressed rule is not run at all -- its result is discarded by
            # definition, and running it would let a third-party rule that
            # raises abort a run over a migration the author already silenced.
            suppression = (
                find_migration_suppression(rule.rule_id, suppressions)
                if suppressions
                else None
            )
            if suppression is not None:
                self._record_suppression(
                    rule_id=rule.rule_id,
                    suppression=suppression,
                    file_path=file_path,
                    app_label=app_label,
                    migration_name=migration_name,
                )
                continue

            for issue in rule.check_migration(migration):
                issue.severity = get_rule_severity_for_app(
                    issue.rule_id, issue.severity, app_label
                )
                if issue.file_path is None:
                    issue.file_path = file_path
                if issue.app_label is None:
                    issue.app_label = app_label
                if issue.migration_name is None:
                    issue.migration_name = migration_name
                issues.append(issue)

        # Reverse-safety pass: analyse the rollback path (opt-in).
        if self.check_reverse:
            from django_safe_migrations.reverse import analyze_reverse_safety

            issues.extend(
                issue
                for issue in analyze_reverse_safety(
                    migration=migration,
                    app_label=app_label,
                    migration_name=migration_name,
                    file_path=file_path,
                    suppressions=suppressions,
                    suppression_records=self.suppression_records,
                )
                if not self._is_reverse_rule_disabled(issue.rule_id, app_label)
            )

        logger.debug(
            "Migration %s.%s analysis complete: %d issues found",
            app_label,
            migration_name,
            len(issues),
        )

        # Store the freshly computed result for next time.
        if (
            self.cache is not None
            and cache_key is not None
            and content_hash is not None
        ):
            self.cache.set(cache_key, content_hash, issues)

        return issues

    def _migration_content_hash(
        self,
        migration: Migration,
        app_label: str,
        migration_name: str,
        loader: Any,
    ) -> Optional[str]:
        """Compute a dependency-aware content hash for a migration.

        The hash combines the SHA-256 of the migration's own source file with
        those of its transitive dependencies (the graph ``forwards_plan``), so
        a change to any ancestor — which can alter before-state resolution —
        invalidates the entry. Returns ``None`` (uncacheable) if any file in
        the closure cannot be located or read, or if the graph cannot resolve
        the node (e.g. squashed/replaced migrations).

        Args:
            migration: The migration being analysed.
            app_label: Its app label.
            migration_name: Its migration name.
            loader: The active ``MigrationLoader`` (provides the graph).

        Returns:
            A hex digest, or ``None`` if the migration is not safely cacheable.
        """
        from django_safe_migrations.cache import file_sha256

        # Resolve the dependency closure to a deterministic list of file paths.
        paths: list[str] = []
        node = (app_label, migration_name)
        try:
            graph = getattr(loader, "graph", None)
            if graph is not None and node in getattr(graph, "nodes", {}):
                plan = graph.forwards_plan(node)
                for dep in plan:
                    obj = loader.disk_migrations.get(dep)
                    if obj is None:
                        return None
                    dep_path = get_migration_file_path(obj)
                    if not dep_path:
                        return None
                    paths.append(dep_path)
            else:
                # No usable graph node: fall back to the migration's own file.
                own = get_migration_file_path(migration)
                if not own:
                    return None
                paths = [own]
        except Exception:  # noqa: BLE001 - any graph error => uncacheable
            return None

        digest = hashlib.sha256()
        for path in paths:
            file_hash = self._file_hash_memo.get(path)
            if file_hash is None:
                try:
                    file_hash = file_sha256(path)
                except OSError:
                    return None
                self._file_hash_memo[path] = file_hash
            digest.update(file_hash.encode("ascii"))
            digest.update(b"\0")
        return digest.hexdigest()

    def _check_operation(
        self,
        operation: Any,
        operation_index: int,
        operation_line: Optional[int],
        migration: Migration,
        app_label: Optional[str],
        migration_name: Optional[str],
        file_path: Optional[str],
        suppressions: Any,
        loader: Any,
        issues: list[Issue],
        created_models: set[str],
    ) -> None:
        """Run all enabled rules against a single operation.

        The old-field state for ``AlterField`` operations is resolved once
        per operation (not once per rule), avoiding a redundant rebuild of
        the migration state for every rule. Matching issues are appended to
        ``issues`` in place. ``created_models`` holds the models created
        earlier in the migration; rules in ``NEW_TABLE_EXEMPT_RULES`` skip
        operations on them.
        """
        from django.db import migrations as mig_module

        model_name = getattr(operation, "model_name", None)
        on_new_table = bool(created_models and model_name) and (
            str(model_name).lower() in created_models
        )

        # Resolve old field state once per operation (shared by all rules).
        is_alter_field = (
            isinstance(operation, mig_module.AlterField)
            and bool(app_label)
            and bool(migration_name)
        )
        old_field = None
        if is_alter_field:
            old_field = resolve_field_before_operation(
                app_label=app_label,  # type: ignore[arg-type]
                migration_name=migration_name,  # type: ignore[arg-type]
                operation_index=operation_index,
                model_name=operation.model_name,
                field_name=operation.name,
                loader=loader,
            )

        for rule in self.rules:
            # Skip disabled rules (individual, category-based, or per-app)
            if not self._is_rule_enabled(rule.rule_id, app_label):
                continue

            # Skip rules that don't apply to this database
            if not rule.applies_to_db(self.db_vendor):
                continue

            # Skip rules that require a newer Django than is installed
            if not rule.applies_to_django():
                continue

            if on_new_table and rule.rule_id in NEW_TABLE_EXEMPT_RULES:
                continue

            # Inline suppression (migration-scoped or operation-scoped). As in
            # the migration-level loop above, a suppressed rule is skipped
            # rather than run-and-filtered, so a rule that raises cannot abort
            # a run over an operation the author already silenced.
            suppression = (
                find_suppression(
                    rule.rule_id,
                    suppressions,
                    file_path=file_path,
                    operation_line=operation_line,
                )
                if suppressions
                else None
            )
            if suppression is not None:
                self._record_suppression(
                    rule_id=rule.rule_id,
                    suppression=suppression,
                    file_path=file_path,
                    app_label=app_label,
                    migration_name=migration_name,
                    operation_line=operation_line,
                )
                continue

            rule_kwargs: dict[str, object] = {"db_vendor": self.db_vendor}
            if is_alter_field:
                rule_kwargs["old_field"] = old_field

            issue = rule.check(
                operation=operation,
                migration=migration,
                **rule_kwargs,
            )
            if not issue:
                continue

            # Apply severity override from settings (per-app or global)
            issue.severity = get_rule_severity_for_app(
                issue.rule_id, issue.severity, app_label
            )

            # Enrich issue with context
            if issue.file_path is None:
                issue.file_path = file_path
            if issue.line_number is None:
                issue.line_number = operation_line
            if issue.app_label is None:
                issue.app_label = app_label
            if issue.migration_name is None:
                issue.migration_name = migration_name
            if issue.operation_index is None:
                issue.operation_index = operation_index

            logger.debug(
                "Found issue: %s in %s.%s at line %s",
                issue.rule_id,
                app_label,
                migration_name,
                operation_line,
            )
            issues.append(issue)

    def analyze_app(self, app_label: str, loader: Any = None) -> list[Issue]:
        """Analyze all migrations for a Django app.

        Args:
            app_label: The app label (e.g., 'myapp').
            loader: Optional pre-built ``MigrationLoader`` to reuse instead of
                    constructing a new one (which re-reads every migration).

        Returns:
            A list of Issue objects found in the app's migrations.
        """
        from django.db.migrations.loader import MigrationLoader

        issues: list[Issue] = []
        if loader is None:
            loader = MigrationLoader(None, ignore_no_migrations=True)

        # Get all migrations for this app from disk_migrations.
        # Use disk_migrations values directly instead of get_migration()
        # because get_migration() uses graph.nodes, which may not contain
        # replaced/squashed migrations (causing KeyError).
        app_migrations = [
            (name, migration)
            for (app, name), migration in loader.disk_migrations.items()
            if app == app_label
        ]

        # Sort by migration name
        app_migrations.sort(key=lambda x: x[0])
        logger.debug("Analyzing app %s: %d migrations", app_label, len(app_migrations))
        if self.verbose:
            print(
                f"  Checking {app_label} ({len(app_migrations)} migrations)...",
                file=sys.stderr,
            )

        for name, migration in app_migrations:
            issues.extend(
                self.analyze_migration(
                    migration=migration,
                    app_label=app_label,
                    migration_name=name,
                    loader=loader,
                )
            )

        issues.extend(self._check_leaf_migrations(app_label, loader))

        logger.debug("App %s analysis complete: %d issues", app_label, len(issues))
        return issues

    def _check_leaf_migrations(self, app_label: str, loader: Any) -> list[Issue]:
        """Run SM027: more than one leaf migration needs a merge migration.

        A graph-level check, so it runs once per app on a whole-app analysis.
        Settings (disabling, categories, severity overrides) apply as for any
        rule.

        Args:
            app_label: The app label.
            loader: The ``MigrationLoader`` the app was analysed with.

        Returns:
            The SM027 issue, if the app has several leaves.
        """
        from django_safe_migrations.rules.graph import MissingMergeMigrationRule

        rule = next(
            (r for r in self.rules if isinstance(r, MissingMergeMigrationRule)), None
        )
        if (
            rule is None
            or not self._is_rule_enabled(rule.rule_id, app_label)
            or not rule.applies_to_db(self.db_vendor)
            or not rule.applies_to_django()
        ):
            return []
        try:
            leaves = [name for _, name in loader.graph.leaf_nodes(app_label)]
        except Exception:  # noqa: BLE001 -- never let the graph check abort a run
            logger.debug("Could not read leaf nodes for %s", app_label, exc_info=True)
            return []
        issue = type(rule).check_graph(app_label, leaves)
        if issue is None:
            return []
        issue.severity = get_rule_severity_for_app(
            issue.rule_id, issue.severity, app_label
        )
        # Point at a leaf's file: code scanning shows no result without one.
        leaf = loader.disk_migrations.get((app_label, min(leaves)))
        if leaf is not None:
            issue.file_path = get_migration_file_path(leaf)
        return [issue]

    def analyze_all(
        self,
        exclude_apps: Optional[list[str]] = None,
    ) -> list[Issue]:
        """Analyze all migrations in the project.

        Args:
            exclude_apps: List of app labels to exclude (e.g., Django's
                          built-in apps). If None, uses
                          SAFE_MIGRATIONS["EXCLUDED_APPS"] from settings.

        Returns:
            A list of Issue objects found in all migrations.
        """
        from django.db.migrations.loader import MigrationLoader

        if exclude_apps is None:
            exclude_apps = get_excluded_apps()

        issues: list[Issue] = []
        loader = MigrationLoader(None, ignore_no_migrations=True)

        # Get all apps with migrations from disk_migrations
        apps_with_migrations = set(app for (app, _) in loader.disk_migrations.keys())
        logger.debug(
            "Analyzing all apps: %d apps, excluding %s",
            len(apps_with_migrations),
            exclude_apps,
        )

        checked_apps = sorted(a for a in apps_with_migrations if a not in exclude_apps)
        if self.verbose:
            print(
                f"Analyzing {len(checked_apps)} app(s) "
                f"({len(apps_with_migrations) - len(checked_apps)} excluded)...",
                file=sys.stderr,
            )

        for app_label in sorted(apps_with_migrations):
            if app_label in exclude_apps:
                logger.debug("Skipping excluded app: %s", app_label)
                continue
            issues.extend(self.analyze_app(app_label, loader=loader))

        logger.info("Analysis complete: %d total issues found", len(issues))
        if self.verbose:
            print(f"Analysis complete: {len(issues)} issue(s) found", file=sys.stderr)
        return issues

    def analyze_new_migrations(
        self,
        app_label: Optional[str] = None,
        exclude_apps: Optional[list[str]] = None,
    ) -> list[Issue]:
        """Analyze only unapplied (new) migrations.

        This is useful for CI/CD pipelines to only check migrations
        that haven't been applied yet.

        Args:
            app_label: Optional app label to filter by.
            exclude_apps: List of app labels to exclude (e.g., Django's
                          built-in apps). If None, uses
                          SAFE_MIGRATIONS["EXCLUDED_APPS"] from settings.

        Returns:
            A list of Issue objects found in unapplied migrations.
        """
        from django.db import connection
        from django.db.migrations.loader import MigrationLoader

        if exclude_apps is None:
            exclude_apps = get_excluded_apps()

        issues: list[Issue] = []
        loader = MigrationLoader(connection)
        # The loader's view, unlike the recorder's rows, counts a squashed
        # migration as applied once every migration it replaces is.
        applied = loader.applied_migrations

        unapplied_count = 0
        for key in loader.disk_migrations.keys():
            app, name = key
            # Skip excluded apps (Django built-ins, user-configured)
            if app in exclude_apps:
                continue

            # Skip if already applied
            if (app, name) in applied:
                continue

            # Skip if filtering by app
            if app_label and app != app_label:
                continue

            unapplied_count += 1
            logger.debug("Checking unapplied migration: %s.%s", app, name)

            migration = loader.disk_migrations[(app, name)]
            issues.extend(
                self.analyze_migration(
                    migration=migration,
                    app_label=app,
                    migration_name=name,
                    loader=loader,
                )
            )

        logger.info(
            "Analyzed %d unapplied migrations: %d issues found",
            unapplied_count,
            len(issues),
        )
        return issues

    @staticmethod
    def get_summary(issues: list[Issue]) -> dict[str, Any]:
        """Get a summary of the issues found.

        Args:
            issues: List of issues to summarize.

        Returns:
            A dictionary with counts by severity and rule.
        """
        summary: dict[str, Any] = {
            "total": len(issues),
            "by_severity": {
                "error": 0,
                "warning": 0,
                "info": 0,
            },
            "by_rule": {},
            "by_app": {},
        }

        for issue in issues:
            # Count by severity
            severity = issue.severity.value
            summary["by_severity"][severity] += 1

            # Count by rule
            if issue.rule_id not in summary["by_rule"]:
                summary["by_rule"][issue.rule_id] = 0
            summary["by_rule"][issue.rule_id] += 1

            # Count by app
            app = issue.app_label or "unknown"
            if app not in summary["by_app"]:
                summary["by_app"][app] = 0
            summary["by_app"][app] += 1

        return summary
