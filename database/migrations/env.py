from alembic import context

from what_hurts import create_app, models


def run_migrations():
    app = create_app()
    with app.app_context():
        engine = models.db.engine
        options = {
            "target_metadata": models.db.metadata,
            "render_as_batch": engine.dialect.name == "sqlite",
        }
        if context.is_offline_mode():
            context.configure(url=engine.url, literal_binds=True, **options)
            with context.begin_transaction():
                context.run_migrations()
        else:
            try:
                with engine.connect() as connection:
                    context.configure(connection=connection, **options)
                    with context.begin_transaction():
                        context.run_migrations()
            finally:
                engine.dispose()


run_migrations()
