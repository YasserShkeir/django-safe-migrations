"""Tests for deployment-phase classification (django_safe_migrations.classify)."""

from __future__ import annotations

import json
from io import StringIO

import pytest
from django.db import migrations, models

from django_safe_migrations.classify import (
    Phase,
    classify_all,
    classify_migration,
    classify_operation,
    render_report,
)


class _FakeMigration:
    def __init__(self, operations):
        self.operations = operations


def _add(name="a"):
    return migrations.AddField("Order", name, models.IntegerField(default=0))


@pytest.mark.parametrize(
    "operation,category",
    [
        pytest.param(_add("total"), "expand", id="add_field"),
        pytest.param(
            migrations.CreateModel(
                "Invoice", fields=[("id", models.AutoField(primary_key=True))]
            ),
            "expand",
            id="create_model",
        ),
        pytest.param(
            migrations.RemoveField("Order", "total"), "contract", id="remove_field"
        ),
        pytest.param(
            migrations.RenameField("Order", "total", "grand_total"),
            "contract",
            id="rename_field",
        ),
        # AlterField is treated conservatively as contract.
        pytest.param(
            migrations.AlterField("Order", "total", models.BigIntegerField()),
            "contract",
            id="alter_field",
        ),
        pytest.param(
            migrations.RunPython(migrations.RunPython.noop), "data", id="run_python"
        ),
        # Python-only option changes do not affect the phase.
        pytest.param(
            migrations.AlterModelOptions("Order", options={"ordering": ["id"]}),
            None,
            id="alter_model_options",
        ),
    ],
)
def test_classify_operation(operation, category):
    assert classify_operation(operation) == category


@pytest.mark.parametrize(
    "operations,phase",
    [
        pytest.param(
            [
                _add(),
                migrations.AddIndex("Order", models.Index(fields=["a"], name="ix")),
            ],
            Phase.EXPAND,
            id="only_expand",
        ),
        pytest.param(
            [migrations.RemoveField("Order", "a")], Phase.CONTRACT, id="only_contract"
        ),
        pytest.param(
            [migrations.RunPython(migrations.RunPython.noop)],
            Phase.DATA,
            id="only_data",
        ),
        pytest.param(
            [_add(), migrations.RemoveField("Order", "b")], Phase.MIXED, id="mixed"
        ),
        pytest.param(
            [migrations.AlterModelOptions("Order", options={"ordering": ["id"]})],
            Phase.EMPTY,
            id="empty",
        ),
        # database_operations inside SeparateDatabaseAndState are counted.
        pytest.param(
            [
                migrations.SeparateDatabaseAndState(
                    database_operations=[migrations.RemoveField("Order", "a")]
                )
            ],
            Phase.CONTRACT,
            id="separate_database_and_state",
        ),
    ],
)
def test_classify_migration(operations, phase):
    assert classify_migration(_FakeMigration(operations))[0] is phase


def test_classify_migration_counts():
    mig = _FakeMigration([_add(), _add("b"), migrations.RemoveField("Order", "c")])
    assert classify_migration(mig)[1]["expand"] == 2


class TestClassifyAll:
    """Loader-based classification of the test project."""

    def test_classifies_testapp(self):
        """The testapp migrations are classified with valid phase labels."""
        results = classify_all(app_labels=["testapp"])
        assert results
        valid = {p.value for p in Phase}
        for r in results:
            assert r["app_label"] == "testapp"
            assert r["phase"] in valid

    def test_exclude_apps(self):
        """Excluded apps are omitted from the results."""
        results = classify_all(exclude_apps=["testapp"])
        assert all(r["app_label"] != "testapp" for r in results)


class TestRenderReport:
    """Report rendering."""

    def test_json_output(self):
        """JSON output is parseable and wraps a migrations list."""
        results = [
            {
                "app_label": "shop",
                "migration_name": "0001_initial",
                "phase": "expand",
                "counts": {"expand": 1, "contract": 0, "data": 0},
            }
        ]
        out = StringIO()
        render_report(results, "json", out)
        data = json.loads(out.getvalue())
        assert data["migrations"][0]["phase"] == "expand"

    def test_console_output(self):
        """Console output includes the phase and a summary line."""
        results = [
            {
                "app_label": "shop",
                "migration_name": "0001_initial",
                "phase": "expand",
                "counts": {"expand": 1, "contract": 0, "data": 0},
            }
        ]
        out = StringIO()
        render_report(results, "console", out)
        text = out.getvalue()
        assert "expand" in text
        assert "Summary" in text

    def test_console_empty(self):
        """An empty result set renders a friendly message."""
        out = StringIO()
        render_report([], "console", out)
        assert "No migrations" in out.getvalue()
