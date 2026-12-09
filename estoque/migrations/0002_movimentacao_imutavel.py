from django.db import migrations


def criar_locais_fixos(apps, schema_editor):
    Local = apps.get_model("estoque", "Local")
    for tipo in ("estoque", "defeito", "externo"):
        Local.objects.get_or_create(tipo=tipo, pessoa=None, setor=None, equipamento=None)


class Migration(migrations.Migration):
    dependencies = [("estoque", "0001_initial")]
    operations = [
        # Movimentações são o histórico oficial: nem o banco aceita alterá-las ou apagá-las.
        migrations.RunSQL(
            """
            CREATE OR REPLACE FUNCTION estoque_movimentacao_imutavel() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Movimentações de estoque não podem ser alteradas nem apagadas (use um estorno).';
            END;
            $$ LANGUAGE plpgsql;
            CREATE TRIGGER estoque_movimentacao_imutavel
                BEFORE UPDATE OR DELETE ON estoque_movimentacao
                FOR EACH ROW EXECUTE FUNCTION estoque_movimentacao_imutavel();
            """,
            """
            DROP TRIGGER IF EXISTS estoque_movimentacao_imutavel ON estoque_movimentacao;
            DROP FUNCTION IF EXISTS estoque_movimentacao_imutavel();
            """,
        ),
        migrations.RunPython(criar_locais_fixos, migrations.RunPython.noop),
    ]
