from alembic import context

from app.db import engine
from app.models import Base


def include(obj, name, type_, reflected, compare_to):
    if type_ == "table" and (name == "spatial_ref_sys" or name.startswith("telemetry_")):
        return False
    return not (type_ == "index" and name and name.startswith("idx_"))


with engine.connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata, include_object=include)
    with context.begin_transaction():
        context.run_migrations()
    conn.commit()
