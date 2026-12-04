from django.contrib.postgres.operations import TrigramExtension, UnaccentExtension
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        TrigramExtension(),
        UnaccentExtension(),
        # unaccent() não é IMMUTABLE; este invólucro permite usá-la em coluna gerada e índice.
        migrations.RunSQL(
            """
            CREATE OR REPLACE FUNCTION public.f_normaliza(text) RETURNS text AS
            $$ SELECT lower(public.unaccent('public.unaccent'::regdictionary, $1)) $$
            LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT;
            """,
            "DROP FUNCTION IF EXISTS public.f_normaliza(text);",
        ),
    ]
