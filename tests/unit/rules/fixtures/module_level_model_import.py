"""A RunPython module that imports models at the top, as SM037 warns about."""

from django.db.models import F

from tests.test_project.testapp.models import User


def uses_imported_model(apps, schema_editor):
    User.objects.update(username=F("username"))


def uses_only_query_expressions(apps, schema_editor):
    apps.get_model("testapp", "User").objects.update(username=F("username"))


def does_not_use_it(apps, schema_editor):
    pass
