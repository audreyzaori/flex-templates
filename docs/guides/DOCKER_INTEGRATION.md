# Docker Integration Guide

FlexKit is a normal pip-installable package (`flexkit`). Your app depends on it and imports
`flexkit.*`; no namespace merging or `PYTHONPATH` setup is needed.

## Dockerfile

```dockerfile
FROM python:3.12-slim
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .   # pulls flex-templates as a dependency

COPY main.py alembic.ini ./
CMD ["sh", "-c", "alembic upgrade head && python main.py"]
```

Declare `flex-templates` in your `pyproject.toml` dependencies (or `pip install flex-templates`
explicitly). Framework assets and migrations ship inside the package (`src/flexkit/assets`,
`src/flexkit/database/migrations`).

## Local development

```bash
pip install -e ../flex-templates   # editable framework checkout
pip install -e .                   # your app
python main.py
```

## Common pitfalls

### `ModuleNotFoundError: No module named 'flexkit'`

The framework is not installed in the active environment. Run `pip install flex-templates`
(or `pip install -e` the checkout) in the same interpreter that runs your app.

### Your routes or views are not discovered

Pass your packages explicitly: `mount_routes(app, packages=["flexkit.api.routes", "myapp.routes"])`
and `FletRouter(nav_service, views_packages=["flexkit.views", "myapp.views"])`.
