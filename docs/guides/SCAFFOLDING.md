---
title: "Scaffolding a CRUD entity"
category: guide
audience: [developer, agent]
related:
  - ADDING_STUFF.md
  - API_DEVELOPMENT.md
  - ../examples/API_PATTERN_TEMPLATE.md
agent_priority: medium
---

# Scaffolding a CRUD entity

```bash
flex new entity Category            # writes into the current directory
flex new entity Category --out ./myapp
```

The name must be CamelCase (`Invoice`, `OrderLine`). Keywords and `Base` are rejected.

## What it creates

| File | Contents |
|---|---|
| `models/category.py` | SQLAlchemy model |
| `repositories/category_repository.py` | CRUD repository |
| `services/category_service.py` | `SimpleService` with create/get/list/update/delete |
| `api/routes/categories.py` | Routes (file name is the URL, so it is the **plural**) |
| `tests/test_category.py` | Starter test |

Generated imports are rooted at `--out` (`from models.category import ...`). If your code lives
in a package, prefix them.

## Rules worth knowing

- **Plural**: `s|x|z|ch|sh` -> `+es` (`Status` -> `statuses`); consonant + `y` -> `ies`
  (`Category` -> `categories`); otherwise `+s`.
- **Update allow-list**: the service's `update` only applies `{"name", "is_active"}`. Any
  other key is **silently ignored**, which prevents mass-assignment. Extend the set in
  `services/<name>_service.py` when you add columns, or PATCH will look like it works and change nothing.
- **Safe to re-run**: if any target file exists it refuses and writes nothing. All templates are
  rendered before the first write, so a template error never leaves half a scaffold.

## What it does not do

1. Import the model where Alembic can see it (`src/flexkit/database/migrations/env.py` metadata).
2. Create the migration: `alembic revision --autogenerate -m "add category"` then `alembic upgrade head`.
3. Wire the service in `main.py` (the only file that names concrete classes).
