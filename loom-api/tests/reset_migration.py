from sqlalchemy import create_engine, text

e = create_engine(
    "postgresql+psycopg://loom:6GHNegRkjLZXPAzWKtxPakNGHMRHTCejNLPBkW4L@loom-db:5432/loom"
)
with e.begin() as c:
    c.execute(text("ALTER TABLE skill_versions DROP COLUMN IF EXISTS status"))
    c.execute(text("UPDATE alembic_version SET version_num = '0018'"))
print("Reset to 0018")