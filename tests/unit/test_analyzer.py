"""Tests for the MigrationAnalyzer."""

import pytest
from django.db import migrations, models
from django.test import override_settings

from django_safe_migrations.analyzer import MigrationAnalyzer


class TestMigrationAnalyzer:
    """Tests for MigrationAnalyzer."""

    def test_analyze_migration_finds_issues(self, mock_migration_factory):
        """Test that analyzer finds issues in a migration."""
        # Create migration with an unsafe operation
        operation = migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),  # NOT NULL, no default
        )
        migration = mock_migration_factory([operation])

        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        issues = analyzer.analyze_migration(migration)

        assert len(issues) >= 1
        assert any(issue.rule_id == "SM001" for issue in issues)

    def test_analyze_migration_multiple_operations(self, mock_migration_factory):
        """Test analyzer with multiple operations."""
        operations = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # Unsafe
            ),
            migrations.AddField(
                model_name="user",
                name="nickname",
                field=models.CharField(max_length=100, null=True),  # Safe
            ),
            migrations.RemoveField(
                model_name="user",
                name="old_field",
            ),  # Warning
        ]
        migration = mock_migration_factory(operations)

        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        issues = analyzer.analyze_migration(migration)

        # Should find SM001 (NOT NULL) and SM002 (RemoveField)
        rule_ids = {issue.rule_id for issue in issues}
        assert "SM001" in rule_ids
        assert "SM002" in rule_ids

    def test_db_vendor_filtering(self, mock_migration_factory):
        """Test that rules are filtered by database vendor."""
        # AddIndex is only flagged on PostgreSQL
        operation = migrations.AddIndex(
            model_name="user",
            index=models.Index(fields=["email"], name="email_idx"),
        )
        migration = mock_migration_factory([operation])

        # PostgreSQL should flag this
        pg_analyzer = MigrationAnalyzer(db_vendor="postgresql")
        pg_issues = pg_analyzer.analyze_migration(migration)
        assert any(issue.rule_id == "SM010" for issue in pg_issues)

        # SQLite should not flag this
        sqlite_analyzer = MigrationAnalyzer(db_vendor="sqlite")
        sqlite_issues = sqlite_analyzer.analyze_migration(migration)
        assert not any(issue.rule_id == "SM010" for issue in sqlite_issues)

    def test_get_summary(self):
        """get_summary counts issues by severity, rule and app."""
        from django_safe_migrations.rules.base import Issue, Severity

        issues = [
            Issue("SM001", Severity.ERROR, "op", "m", app_label="a"),
            Issue("SM001", Severity.ERROR, "op", "m", app_label="b"),
            Issue("SM002", Severity.WARNING, "op", "m", app_label="a"),
        ]
        summary = MigrationAnalyzer.get_summary(issues)
        assert summary["total"] == 3
        assert summary["by_severity"]["error"] == 2
        assert summary["by_severity"]["warning"] == 1
        assert summary["by_rule"] == {"SM001": 2, "SM002": 1}
        assert summary["by_app"] == {"a": 2, "b": 1}

    def test_custom_rules(self, mock_migration_factory):
        """Test analyzer with custom rule set."""
        from django_safe_migrations.rules.add_field import NotNullWithoutDefaultRule

        # Only use one specific rule
        analyzer = MigrationAnalyzer(
            rules=[NotNullWithoutDefaultRule()],
            db_vendor="postgresql",
        )

        operation = migrations.RemoveField(
            model_name="user",
            name="old_field",
        )
        migration = mock_migration_factory([operation])

        issues = analyzer.analyze_migration(migration)

        # Should not find SM002 because we only loaded SM001
        assert not any(issue.rule_id == "SM002" for issue in issues)

    def test_disabled_rules_via_constructor(self, mock_migration_factory):
        """Test that disabled_rules parameter skips specified rules."""
        operations = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # Would trigger SM001
            ),
            migrations.RemoveField(
                model_name="user",
                name="old_field",
            ),  # Would trigger SM002
        ]
        migration = mock_migration_factory(operations)

        # Disable SM001
        analyzer = MigrationAnalyzer(
            db_vendor="postgresql",
            disabled_rules=["SM001"],
        )
        issues = analyzer.analyze_migration(migration)

        # SM001 should be skipped, SM002 should still be found
        assert not any(issue.rule_id == "SM001" for issue in issues)
        assert any(issue.rule_id == "SM002" for issue in issues)

    @override_settings(
        SAFE_MIGRATIONS={
            "ENABLED_RULES": ["SM001"],
        }
    )
    def test_enabled_rules_via_config(self, mock_migration_factory):
        """Only the rules listed in ENABLED_RULES run."""
        operations = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # Would trigger SM001
            ),
            migrations.RemoveField(
                model_name="user",
                name="old_field",
            ),  # Would trigger SM002
        ]
        migration = mock_migration_factory(operations)

        analyzer = MigrationAnalyzer(
            db_vendor="postgresql",
        )
        issues = analyzer.analyze_migration(migration)

        # SM001 should still be found because it is enabled, SM002 should be skipped
        assert any(issue.rule_id == "SM001" for issue in issues)
        assert not any(issue.rule_id == "SM002" for issue in issues)

    @override_settings(
        SAFE_MIGRATIONS={
            "ENABLED_RULES": ["SM001", "SM002"],
            "DISABLED_RULES": ["SM001"],
        }
    )
    def test_disabled_rule_wins_over_enabled_rule(self, mock_migration_factory):
        """A rule in both ENABLED_RULES and DISABLED_RULES does not run."""
        operations = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # Would trigger SM001
            ),
            migrations.RemoveField(
                model_name="user",
                name="old_field",
            ),  # Would trigger SM002
        ]
        migration = mock_migration_factory(operations)

        analyzer = MigrationAnalyzer(
            db_vendor="postgresql",
        )
        issues = analyzer.analyze_migration(migration)

        # SM001 should not be run, but SM002 should be run
        assert not any(issue.rule_id == "SM001" for issue in issues)
        assert any(issue.rule_id == "SM002" for issue in issues)

    @override_settings(
        SAFE_MIGRATIONS={
            "ENABLED_RULES": [],
        }
    )
    def test_empty_enabled_rules_runs_all(self, mock_migration_factory):
        """An empty ENABLED_RULES runs every rule."""
        operations = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # Would trigger SM001
            ),
            migrations.RemoveField(
                model_name="user",
                name="old_field",
            ),  # Would trigger SM002
        ]
        migration = mock_migration_factory(operations)

        analyzer = MigrationAnalyzer(
            db_vendor="postgresql",
        )
        issues = analyzer.analyze_migration(migration)

        # Both should be raised
        assert any(issue.rule_id == "SM001" for issue in issues)
        assert any(issue.rule_id == "SM002" for issue in issues)

    @override_settings(SAFE_MIGRATIONS={"ENABLED_RULES": ["SM001"]})
    def test_constructor_disabled_rules_ignores_enabled_rules(
        self, mock_migration_factory
    ):
        """``disabled_rules=`` replaces the settings, ENABLED_RULES included."""
        operations = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # Would trigger SM001
            ),
            migrations.RemoveField(
                model_name="user",
                name="old_field",
            ),  # Would trigger SM002
        ]
        migration = mock_migration_factory(operations)

        analyzer = MigrationAnalyzer(db_vendor="postgresql", disabled_rules=[])
        issues = analyzer.analyze_migration(migration)

        assert any(issue.rule_id == "SM001" for issue in issues)
        assert any(issue.rule_id == "SM002" for issue in issues)


class TestErrorRecovery:
    """Tests for error recovery with malformed migrations."""

    def test_migration_module_not_importable(self, mock_migration_factory):
        """An issue from an unimportable migration module is still enriched."""
        operation = migrations.AddField(
            "user", "email", models.CharField(max_length=255)
        )
        migration = mock_migration_factory([operation])
        migration.__module__ = "nonexistent.migrations.0001_test"

        issues = MigrationAnalyzer(db_vendor="postgresql").analyze_migration(migration)

        sm001 = [i for i in issues if i.rule_id == "SM001"]
        assert len(sm001) == 1
        assert sm001[0].file_path is None
        assert sm001[0].line_number is None
        assert (sm001[0].app_label, sm001[0].migration_name) == (
            "testapp",
            "0001_test",
        )

    def test_analyze_empty_app(self):
        """An app with no migrations yields no issues."""
        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        assert analyzer.analyze_app("nonexistent_app_12345") == []


class _MalformedOperation:
    """An operation-like object missing every expected attribute."""


class _UnusualField:
    """A field with unexpected attribute types."""

    null = "not_a_bool"
    default = object()
    unique = 123


@pytest.mark.parametrize(
    "operations",
    [
        pytest.param([], id="no_operations"),
        pytest.param([_MalformedOperation()], id="operation_without_attributes"),
        pytest.param(
            [migrations.AddField("user", "test_field", _UnusualField())],
            id="field_with_unusual_attributes",
        ),
        # A lambda has no retrievable source for the RunPython rules.
        pytest.param(
            [migrations.RunPython(code=lambda apps, schema_editor: None)],
            id="runpython_lambda",
        ),
    ],
)
def test_malformed_input_does_not_crash(mock_migration_factory, operations):
    migration = mock_migration_factory(operations)
    issues = MigrationAnalyzer(db_vendor="postgresql").analyze_migration(migration)
    assert isinstance(issues, list)
    if not operations:
        assert issues == []


class TestAnalyzeAll:
    """Tests for MigrationAnalyzer.analyze_all."""

    @pytest.mark.parametrize(
        "excluded",
        # Excluding only testapp still analyses django.contrib migrations,
        # which include an AlterField after another operation.
        [("testapp",), ("testapp", "admin", "auth", "contenttypes")],
        ids=["one", "several"],
    )
    def test_analyze_all_excludes_apps(self, excluded):
        """analyze_all skips every app in exclude_apps."""
        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        issues = analyzer.analyze_all(exclude_apps=list(excluded))
        assert all(issue.app_label not in excluded for issue in issues)

    def test_analyze_all_includes_testapp(self):
        """Test that analyze_all finds issues in testapp when not excluded."""
        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        # Exclude Django built-ins but include testapp
        issues = analyzer.analyze_all(
            exclude_apps=[
                "admin",
                "auth",
                "contenttypes",
                "sessions",
                "messages",
                "staticfiles",
            ]
        )
        testapp_issues = [i for i in issues if i.app_label == "testapp"]
        assert len(testapp_issues) > 0


class TestAnalyzeNewMigrations:
    """Tests for MigrationAnalyzer.analyze_new_migrations."""

    def _make_mock_loader(self, disk_migrations):
        """Create a mock MigrationLoader with given disk_migrations."""
        from unittest.mock import MagicMock

        loader = MagicMock()
        loader.disk_migrations = disk_migrations
        return loader

    def test_analyze_new_migrations_with_app_filter(self, mock_migration_factory):
        """Test analyze_new_migrations filters by app_label."""
        from unittest.mock import MagicMock, patch

        mig_testapp = mock_migration_factory(
            [migrations.RemoveField(model_name="user", name="old_field")],
            app_label="testapp",
            name="0001_initial",
        )
        mig_other = mock_migration_factory(
            [migrations.RemoveField(model_name="user", name="old_field")],
            app_label="otherapp",
            name="0001_initial",
        )

        disk = {
            ("testapp", "0001_initial"): mig_testapp,
            ("otherapp", "0001_initial"): mig_other,
        }
        mock_loader = self._make_mock_loader(disk)
        mock_loader.get_migration.side_effect = lambda app, name: disk[(app, name)]

        mock_recorder = MagicMock()
        mock_recorder.applied_migrations.return_value = set()

        with (
            patch(
                "django.db.migrations.loader.MigrationLoader",
                return_value=mock_loader,
            ),
            patch(
                "django.db.migrations.recorder.MigrationRecorder",
                return_value=mock_recorder,
            ),
        ):
            analyzer = MigrationAnalyzer(db_vendor="postgresql")
            issues = analyzer.analyze_new_migrations(app_label="testapp")
            for issue in issues:
                assert issue.app_label == "testapp"
            assert len(issues) > 0

    def test_analyze_new_migrations_nonexistent_app(self):
        """Test analyze_new_migrations with non-existent app returns empty."""
        from unittest.mock import MagicMock, patch

        mock_loader = self._make_mock_loader({("testapp", "0001_initial"): None})
        mock_recorder = MagicMock()
        mock_recorder.applied_migrations.return_value = set()

        with (
            patch(
                "django.db.migrations.loader.MigrationLoader",
                return_value=mock_loader,
            ),
            patch(
                "django.db.migrations.recorder.MigrationRecorder",
                return_value=mock_recorder,
            ),
        ):
            analyzer = MigrationAnalyzer(db_vendor="postgresql")
            issues = analyzer.analyze_new_migrations(app_label="nonexistent_app_xyz")
            assert issues == []

    def test_analyze_new_migrations_skips_applied(self, mock_migration_factory):
        """Test that already-applied migrations are skipped."""
        from unittest.mock import MagicMock, patch

        mig = mock_migration_factory(
            [migrations.RemoveField(model_name="user", name="old_field")],
            app_label="testapp",
            name="0001_initial",
        )
        disk = {("testapp", "0001_initial"): mig}
        mock_loader = self._make_mock_loader(disk)

        mock_recorder = MagicMock()
        # Mark the migration as already applied
        mock_recorder.applied_migrations.return_value = {("testapp", "0001_initial")}

        with (
            patch(
                "django.db.migrations.loader.MigrationLoader",
                return_value=mock_loader,
            ),
            patch(
                "django.db.migrations.recorder.MigrationRecorder",
                return_value=mock_recorder,
            ),
        ):
            analyzer = MigrationAnalyzer(db_vendor="postgresql")
            issues = analyzer.analyze_new_migrations()
            assert issues == []

    def test_analyze_new_migrations_excludes_apps(self, mock_migration_factory):
        """Test that analyze_new_migrations honors the exclude_apps list."""
        from unittest.mock import MagicMock, patch

        unsafe = [
            migrations.AddField(
                model_name="user",
                name="email",
                field=models.CharField(max_length=255),  # NOT NULL, no default
            )
        ]
        disk = {
            ("testapp", "0001_initial"): mock_migration_factory(
                unsafe, app_label="testapp", name="0001_initial"
            ),
            ("admin", "0001_initial"): mock_migration_factory(
                unsafe, app_label="admin", name="0001_initial"
            ),
        }
        mock_loader = self._make_mock_loader(disk)
        mock_recorder = MagicMock()
        mock_recorder.applied_migrations.return_value = set()

        with (
            patch(
                "django.db.migrations.loader.MigrationLoader",
                return_value=mock_loader,
            ),
            patch(
                "django.db.migrations.recorder.MigrationRecorder",
                return_value=mock_recorder,
            ),
        ):
            analyzer = MigrationAnalyzer(db_vendor="postgresql")
            issues = analyzer.analyze_new_migrations(exclude_apps=["admin"])

        analyzed_apps = {issue.app_label for issue in issues}
        assert "admin" not in analyzed_apps
        assert "testapp" in analyzed_apps


class TestSeparateDatabaseAndState:
    """Operations wrapped in SeparateDatabaseAndState must still be analyzed."""

    def test_wrapped_database_operation_is_analyzed(self, mock_migration_factory):
        """An unsafe op inside database_operations is detected (was a blind spot)."""
        unsafe = migrations.AddField(
            model_name="user",
            name="email",
            field=models.CharField(max_length=255),  # NOT NULL, no default
        )
        sds = migrations.SeparateDatabaseAndState(
            database_operations=[unsafe],
            state_operations=[],
        )
        migration = mock_migration_factory([sds])

        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        issues = analyzer.analyze_migration(
            migration, app_label="testapp", migration_name="0001_test"
        )

        assert "SM001" in {issue.rule_id for issue in issues}

    def test_empty_separate_database_and_state_is_safe(self, mock_migration_factory):
        """A SeparateDatabaseAndState with no database_operations yields nothing."""
        sds = migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[],
        )
        migration = mock_migration_factory([sds])

        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        issues = analyzer.analyze_migration(
            migration, app_label="testapp", migration_name="0001_test"
        )

        assert issues == []


class AddIndexConcurrently(migrations.AddIndex):
    """Stand-in for django.contrib.postgres's operation (it needs psycopg)."""


def _create_model(name, *fields):
    return migrations.CreateModel(
        name=name, fields=[("id", models.BigAutoField(primary_key=True)), *fields]
    )


def _fk(to, **kwargs):
    return models.ForeignKey(to, on_delete=models.CASCADE, **kwargs)


class TestModelCreatedInSameMigration:
    """Operations on a table this migration created skip existing-table rules."""

    def _rule_ids(self, mock_migration_factory, operations):
        migration = mock_migration_factory(operations)
        issues = MigrationAnalyzer(db_vendor="postgresql").analyze_migration(
            migration, app_label="testapp", migration_name="0001_test"
        )
        return {(issue.rule_id, issue.operation) for issue in issues}

    def test_circular_foreign_key_initial_migration(self, mock_migration_factory):
        """Makemigrations output for a circular foreign key passes (regression).

        Its AddField, AddConstraint and AddIndex on the new tables failed the
        run with three ERRORs.
        """
        found = self._rule_ids(
            mock_migration_factory,
            [
                _create_model("Author"),
                _create_model("Book", ("author", _fk("testapp.author"))),
                migrations.AddField("author", "favorite_book", _fk("testapp.book")),
                migrations.AddConstraint(
                    "book",
                    models.UniqueConstraint(fields=["author"], name="one_per_author"),
                ),
                migrations.AddIndex(
                    "author", models.Index(fields=["id"], name="author_id_idx")
                ),
                # A model this migration did not create is still checked.
                migrations.AddField("publisher", "owner", _fk("testapp.author")),
            ],
        )
        assert found == {
            ("SM001", "AddField(publisher.owner)"),
            ("SM005", "AddField(publisher.owner)"),
        }

    def test_rules_that_apply_to_a_new_table_still_run(self, mock_migration_factory):
        """Rules that hold for a new table still run on it.

        CONCURRENTLY in an atomic migration fails on any table, and the naming
        and index advice apply to new tables too.
        """
        found = self._rule_ids(
            mock_migration_factory,
            [
                _create_model("Author"),
                migrations.AddField("Author", "order", models.IntegerField(null=True)),
                migrations.AddField(
                    "author", "mentor", _fk("testapp.author", db_index=False, null=True)
                ),
                AddIndexConcurrently(
                    "author", models.Index(fields=["id"], name="author_id_idx")
                ),
            ],
        )
        assert {rule_id for rule_id, _ in found} == {"SM018", "SM019", "SM025"}

    def test_model_created_inside_separate_database_and_state(
        self, mock_migration_factory
    ):
        """A CreateModel in database_operations also creates the table."""
        found = self._rule_ids(
            mock_migration_factory,
            [
                migrations.SeparateDatabaseAndState(
                    database_operations=[_create_model("Author")],
                    state_operations=[_create_model("Author")],
                ),
                migrations.AddField("author", "name", models.CharField(max_length=9)),
            ],
        )
        assert "SM001" not in {rule_id for rule_id, _ in found}


class TestSquashedMigrations:
    """Tests for handling squashed/replaced migrations without KeyError."""

    def test_analyze_new_migrations_with_squashed_migrations(
        self, mock_migration_factory
    ):
        """Test that analyze_new_migrations handles squashed migrations."""
        from unittest.mock import MagicMock, patch

        old_mig = mock_migration_factory(
            [
                migrations.AddField(
                    model_name="user",
                    name="email",
                    field=models.CharField(max_length=255, null=True),
                )
            ],
            app_label="testapp",
            name="0001_initial",
        )
        squash_mig = mock_migration_factory(
            [
                migrations.AddField(
                    model_name="user",
                    name="email",
                    field=models.CharField(max_length=255, null=True),
                )
            ],
            app_label="testapp",
            name="0002_squashed",
        )
        squash_mig.replaces = [("testapp", "0001_initial")]

        disk = {
            ("testapp", "0001_initial"): old_mig,
            ("testapp", "0002_squashed"): squash_mig,
        }

        mock_loader = MagicMock()
        mock_loader.disk_migrations = disk
        mock_loader.graph.nodes = {("testapp", "0002_squashed"): squash_mig}

        mock_recorder = MagicMock()
        mock_recorder.applied_migrations.return_value = set()

        with (
            patch(
                "django.db.migrations.loader.MigrationLoader",
                return_value=mock_loader,
            ),
            patch(
                "django.db.migrations.recorder.MigrationRecorder",
                return_value=mock_recorder,
            ),
        ):
            analyzer = MigrationAnalyzer(db_vendor="postgresql")
            # Should NOT raise KeyError
            issues = analyzer.analyze_new_migrations()
            assert isinstance(issues, list)


@pytest.mark.parametrize(
    "config,operation,rule_id,severity",
    [
        pytest.param(
            {"RULE_SEVERITY": {"SM002": "INFO"}, "EXCLUDED_APPS": []},
            migrations.RemoveField("user", "old_field"),
            "SM002",
            "info",
            id="warning_downgraded_to_info",
        ),
        pytest.param(
            {},
            migrations.RemoveField("user", "old_field"),
            "SM002",
            "warning",
            id="default_without_override",
        ),
        pytest.param(
            {"RULE_SEVERITY": {"SM001": "WARNING"}, "EXCLUDED_APPS": []},
            migrations.AddField("user", "email", models.CharField(max_length=255)),
            "SM001",
            "warning",
            id="error_downgraded_to_warning",
        ),
    ],
)
def test_severity_override(
    mock_migration_factory, config, operation, rule_id, severity
):
    with override_settings(SAFE_MIGRATIONS=config):
        issues = MigrationAnalyzer(db_vendor="postgresql").analyze_migration(
            mock_migration_factory([operation])
        )
    matching = [i for i in issues if i.rule_id == rule_id]
    assert [i.severity.value for i in matching] == [severity]


class TestMissingMergeMigration:
    """SM027 runs once per app on a whole-app analysis."""

    def _loader(self, leaves):
        from unittest.mock import MagicMock

        loader = MagicMock()
        loader.disk_migrations = {}
        loader.graph.leaf_nodes.return_value = [("shop", name) for name in leaves]
        return loader

    def test_two_leaves_report_sm027(self):
        issues = MigrationAnalyzer(db_vendor="postgresql").analyze_app(
            "shop", loader=self._loader(["0004_leaf_b", "0004_leaf_a"])
        )
        (issue,) = issues
        assert (issue.rule_id, issue.severity.value) == ("SM027", "error")
        assert issue.app_label == "shop"
        assert "0004_leaf_a, 0004_leaf_b" in issue.message
        assert "makemigrations --merge shop" in issue.message

    def test_one_leaf_reports_nothing(self):
        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        assert analyzer.analyze_app("shop", loader=self._loader(["0004_x"])) == []

    @override_settings(SAFE_MIGRATIONS={"DISABLED_RULES": ["SM027"]})
    def test_disabled_sm027_reports_nothing(self):
        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        loader = self._loader(["0004_a", "0004_b"])
        assert analyzer.analyze_app("shop", loader=loader) == []

    @override_settings(SAFE_MIGRATIONS={"RULE_SEVERITY": {"SM027": "WARNING"}})
    def test_severity_override_applies(self):
        analyzer = MigrationAnalyzer(db_vendor="postgresql")
        (issue,) = analyzer.analyze_app("shop", loader=self._loader(["a", "b"]))
        assert issue.severity.value == "warning"

    def test_graph_error_does_not_abort(self):
        loader = self._loader([])
        loader.graph.leaf_nodes.side_effect = RuntimeError("broken graph")
        assert (
            MigrationAnalyzer(db_vendor="postgresql").analyze_app("shop", loader=loader)
            == []
        )
