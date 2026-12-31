"""Make an email address name one account, however its letters are typed.

Two accounts whose addresses differ only in case may belong to two people, or
hold products each, so nothing here merges or deletes them. The migration stops,
changes nothing and names them by id (not by address: the message ends up in the
deployment log). Settle them by hand, then migrate again.
"""

from django.db import migrations, models
from django.db.models.functions import Lower


def stop_on_duplicates(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    accounts = {}
    rows = User.objects.order_by("pk").annotate(lowered=Lower("email"))
    for pk, lowered in rows.values_list("pk", "lowered"):
        accounts.setdefault(lowered, []).append(f"#{pk}")
    repeated = [", ".join(ids) for ids in accounts.values() if len(ids) > 1]
    if repeated:
        raise RuntimeError(
            "These accounts share an email address that differs only in case: "
            + "; ".join(repeated)
            + ". Nothing was changed. Correct the addresses by hand before migrating."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_drop_unused_reset_token"),
    ]

    operations = [
        migrations.RunPython(stop_on_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(
                Lower("email"),
                name="user_email_unique_ignoring_case",
                violation_error_message="This email address is already in use.",
            ),
        ),
    ]
