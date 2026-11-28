"""Tests for RemoveField and DeleteModel rules."""

from django_safe_migrations.rules.base import Severity
from django_safe_migrations.rules.remove_field import (
    DropColumnUnsafeRule,
    DropTableUnsafeRule,
)


class TestDropColumnUnsafeRule:
    """Tests for DropColumnUnsafeRule (SM002)."""

    def test_detects_remove_field(self, remove_field_operation, mock_migration):
        """Test that rule detects RemoveField operations."""
        rule = DropColumnUnsafeRule()
        issue = rule.check(remove_field_operation, mock_migration)

        assert issue is not None
        assert issue.rule_id == "SM002"
        assert issue.severity == Severity.WARNING
        assert "old_field" in issue.message
        assert "user" in issue.message.lower()


class TestDropTableUnsafeRule:
    """Tests for DropTableUnsafeRule (SM003)."""

    def test_detects_delete_model(self, delete_model_operation, mock_migration):
        """Test that rule detects DeleteModel operations."""
        rule = DropTableUnsafeRule()
        issue = rule.check(delete_model_operation, mock_migration)

        assert issue is not None
        assert issue.rule_id == "SM003"
        assert issue.severity == Severity.WARNING
        assert "OldModel" in issue.message
