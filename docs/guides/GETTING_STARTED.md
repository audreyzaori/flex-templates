---
title: "Getting Started Guide"
category: guide
audience: [developer]
related:
  - ../core/ARCHITECTURE.md
  - QUICKSTART.md
agent_priority: low
---

# Getting Started with FlexTemplates 2.0

**Time: ~1 hour to go from zero to understanding**

This guide walks you through running the demo app in this repo, understanding the architecture,
and making your first change. It assumes you're working directly in this repo (not consuming
`flexkit` as an installed dependency in your own project).

---

## Step 1: Setup (5 minutes)

### Clone & install
```bash
cd flex-templates
pip install -e ".[dev,all]"
```

`dev` brings in pytest/ruff/fakeredis; `all` brings in the redis/pandas/apscheduler-backed
adapters the demo app touches. A bare `pip install -e .` also works — you just won't be able to
run the full test suite or exercise those adapters.

### Verify the install
```bash
python -c "from flexkit.services.user_service import UserService; print('Ready to go')"
```

---

## Step 2: Run the App (3 minutes)

### Start the app
```bash
python run.py
```

On first launch this routes to `/setup` and runs the setup wizard. Once complete, it routes
to `/` on every subsequent launch. Do not run `main.py` directly — it has no setup-check logic.

You'll see:
```
INFO: Uvicorn running on http://127.0.0.1:8080
INFO: Application startup complete
```

The Flet window opens + FastAPI backend is running.

### Seed dev data (optional but recommended)

Before exploring the app, populate it with a sample admin user and products:

```bash
python scripts/seed_dev.py
```

This creates (idempotently — safe to run multiple times):
- Role: `admin`
- User: `admin` / `admin@example.com` — password `admin123` — role `admin`
- 6 sample products (Wireless Keyboard, USB-C Hub, etc.)

Log in with `admin / admin123` to see auth-gated features like the product edit form.
(The seed script hashes this password directly, so it bypasses the 10-character policy that
`create_user` and the API enforce — it is a local dev account only.)

### In the app:
1. Click **Products** in the sidebar → 6 products appear
2. Click **View Details** → product detail page
3. Click **Login** → sign in as `admin / admin123`
4. Navigate back to a product detail → edit form appears for admins
5. Open the **Manage** view → user management (admin only)

**What just happened:** The UI called a service, which called a repository, which saved to the database. All through ActionRequest → ActionResult contracts.

---

## Step 3: Understand the Flow (10 minutes)

### Trace a button click

```
src/flexkit/views/users.py:
  on_click(e):
    # Step 1: Build the request
    request = ActionRequest(
        action="create_user",
        data={"username": "alice", "email": "alice@example.com"}
    )
    # Step 2: Call the service
    result = user_service.execute(request)
    # Step 3: Handle the result
    if result.success:
        page.update()  # refresh UI

src/flexkit/services/user_service.py:
  execute(request):  # receives ActionRequest
    if request.action == "create_user":
        # Step 4: Call repository
        repo = UserRepository(self._factory)
        user = repo.create(request.data)
        # Step 5: Return result
        return ActionResult(
            success=True,
            data={"id": user.id, "username": user.username}
        )

src/flexkit/repositories/user_repository.py:
  create(data):
    # Step 6: Database work
    user = User(username=data["username"], email=data["email"])
    self.session.add(user)
    self.session.commit()
    # Step 7: Return ORM object
    return user
```

**Key insight:** Each layer only talks to the next. Views don't import repositories. Services don't import ORM models directly (they get them from repos). Everything is injected — there is no DI container class; `main.py` constructs services directly and hands them to views via a `props` dict, and to FastAPI routes via `Depends`.

---

## Step 4: Use the Wrapper Methods (5 minutes)

Most services expose convenience wrappers on top of the raw `execute(ActionRequest)` dispatch. Compare:

### Old way (still works):
```python
result = user_service.execute(
    ActionRequest(action="get", data={"id": "123"})
)
user_id = result.data["id"]
```

### New way (easier):
```python
user = user_service.get_user("123")
user_id = user["id"]
```

### All wrapper methods:

**UserService:**
```python
user = user_service.get_user(user_id)
users = user_service.list_users()  # returns list of dicts
user = user_service.create_user(username, email, password)  # password: 10+ chars, <= 72 bytes
success = user_service.delete_user(user_id)

# Staged (for complex operations) — each stage returns its own token
preview = user_service.stage_user_with_roles(username, email, password, role_ids)
confirmed = user_service.confirm_staged(preview["token"])
cancelled = user_service.cancel_staged(preview["token"])
```

**RoleService:**
```python
role = role_service.get_role(role_id)
roles = role_service.list_roles()  # returns list of dicts
role = role_service.create_role(name, description)
success = role_service.delete_role(role_id)
```

---

## Step 5: Run the Tests (5 minutes)

### See what's tested
```bash
pytest tests/ -v --co
```

### Run all tests
```bash
pytest tests/ -q
```

All pass — this repo's own CI (`.github/workflows/test.yml`) runs the same command across
Python 3.10–3.13 on both Ubuntu and Windows.

### Run one test
```bash
pytest tests/test_services.py::TestUserService::test_create_user -v
```

### Run with coverage
```bash
pytest tests/ --cov=flexkit --cov-report=term-missing
```

---

## Step 6: Make Your First Change (15 minutes)

### Scenario: Add a "get_user_by_email" wrapper

1. **Open the UserService**
```bash
# src/flexkit/services/user_service.py
```

2. **Add the wrapper method** (before the closing `class` bracket)
```python
def get_user_by_email(self, email: str) -> dict | None:
    """Convenience method to find a user by email."""
    users = self.list_users()
    for user in users:
        if user["email"] == email:
            return user
    return None
```

3. **Test it** (in Python REPL or a test file)
```python
from flexkit.database.session import SessionFactory
from flexkit.services.user_service import UserService

factory = SessionFactory("sqlite:///dev.db")
service = UserService(factory)

user = service.get_user_by_email("alice@example.com")
print(user)  # {"id": "...", "username": "...", "email": "alice@example.com"}
```

4. **Use it in a view**
```python
# src/flexkit/views/users.py (find where you check email)
user = user_service.get_user_by_email(email_input.value)
if user:
    show_snackbar(f"Found {user['username']}")
else:
    show_snackbar("User not found")
```

---

## Step 7: Understand the Key Files (10 minutes)

### 1. Contracts (src/flexkit/contracts/base.py)
```python
# This is how everything talks
class ActionRequest(BaseModel):
    action: str
    data: dict[str, Any] = {}

class ActionResult(BaseModel):
    success: bool
    data: dict[str, Any] = {}
    error: str | None = None
```

**Why:** Both Flet and FastAPI use the same contracts. Same business logic, different UI.

### 2. main.py (repo root)
```python
# This is where EVERYTHING gets wired — the only file allowed to name concrete classes
factory = SessionFactory(...)
user_repo = UserRepository(factory)
user_service = UserService(factory)
...
props = {"user_service": user_service, ...}  # handed to Flet views
```

**Why:** Only one place to change. Want to swap `UserRepository` for a different one? Change it here — nothing downstream cares.

### 3. Services (src/flexkit/services/)
```python
# Business logic lives here
class UserService(SimpleService):
    def __init__(self, factory: SessionFactory):
        self._factory = factory

    def create(self, data: dict) -> dict:
        # Your business logic
        repo = UserRepository(self._factory)
        user = repo.create(data)
        return {"id": str(user.id)}
```

**Why:** Easy to test — just mock the factory, call the service.

### 4. Repositories (src/flexkit/repositories/)
```python
# Data access lives here
class UserRepository(AbstractRepository):
    model = User

    def create(self, data: dict) -> User:
        # Your ORM logic
        user = User(**data)
        self.session.add(user)
        self.session.commit()
        return user
```

**Why:** If you want to change databases, you only change the repositories.

---

## Step 8: Debug Your First Problem (10 minutes)

### Scenario: Your new wrapper method crashes

```python
user = user_service.get_user_by_email("alice@example.com")
# AttributeError: 'NoneType' object has no attribute '__getitem__'
```

**Debug checklist:**

1. **Does the method exist?**
```bash
grep -n "def get_user_by_email" src/flexkit/services/user_service.py
```

2. **Is it wired where you're calling it from?**
```bash
grep -n "user_service" main.py
```

3. **What's actually being called?**
```python
# Add a print statement
def get_user_by_email(self, email: str):
    users = self.list_users()
    print(f"DEBUG: users = {users}")  # See what we got
    for user in users:
        print(f"DEBUG: checking {user['email']} == {email}")
        if user["email"] == email:
            return user
    return None
```

4. **Run the test again**
```bash
# Look at the debug output
# If users is empty → database has no users
# If None is returned → no email match (typo in email?)
```

5. **Check the repository**
```bash
# Did list() actually return users?
from flexkit.repositories.user_repository import UserRepository
from flexkit.database.session import SessionFactory

factory = SessionFactory("sqlite:///dev.db")
repo = UserRepository(factory)
all_users = repo.list()
print(f"DB has {len(all_users)} users")
for u in all_users:
    print(f"  {u.username}: {u.email}")
```

---

## Step 9: Read the Code (15 minutes)

In this order:

1. **[src/flexkit/contracts/base.py](../../src/flexkit/contracts/base.py)** — The contracts (ActionRequest, ActionResult)
2. **[src/flexkit/services/user_service.py](../../src/flexkit/services/user_service.py)** — A complete service example
3. **[src/flexkit/repositories/user_repository.py](../../src/flexkit/repositories/user_repository.py)** — A repository example
4. **[src/flexkit/api/routes/users.py](../../src/flexkit/api/routes/users.py)** — API endpoints using the service
5. **[src/flexkit/views/home.py](../../src/flexkit/views/home.py)** — A Flet view using the service

Each is ~100 lines. See how they talk to each other.

---

## Step 10: Do the Exercises (remaining time)

### Exercise 1: Add a wrapper method (5 min)
Add `get_role_by_name(name)` to RoleService. Test it.

### Exercise 2: Use it in the UI (10 min)
Add a Flet control that searches for a role by name. Wire it up.

### Exercise 3: Add an API endpoint (15 min)
Add a `GET /roles/by-name/{name}` endpoint that uses the role service.

### Exercise 4: Write a test (10 min)
Test the new endpoint with httpx.AsyncClient.

---

## Common Questions at This Point

**Q: Where does `user_service` come from in the view?**
A: It's in `props`. The router injects it. See [src/flexkit/ui/router.py](../../src/flexkit/ui/router.py).

**Q: What if I want to add a field to User?**
A: 1) Edit `src/flexkit/models/user.py` 2) Run `alembic revision --autogenerate -m "add field"` 3) Run `alembic upgrade head`

**Q: Can I use this for web apps (Flask, Django)?**
A: Yes! The services and repositories work anywhere. The contracts are framework-agnostic.

**Q: Is the database production-ready?**
A: For dev: yes (SQLite). For prod: switch to PostgreSQL (change one connection string).

**Q: How do I deploy this?**
A: Flet: package with `flet build` → exe/dmg. FastAPI: docker + gunicorn. See [ONBOARDING_DEPLOYMENT.md](ONBOARDING_DEPLOYMENT.md).

**Q: How do I use flexkit in my own project instead of forking this repo?**
A: `pip install flex-templates` (with whichever extras you need), then pass your own package(s)
to `mount_routes(..., packages=[...])` and `FletRouter(..., views_packages=[...])` alongside or
instead of `flexkit`'s own. This repo's `main.py` is the reference for how to wire that up.

---

## You're Done! 🎉

You now understand:

- ✅ How the architecture works (contracts, services, repos)
- ✅ How to run the app and tests
- ✅ How to use wrapper methods for convenience
- ✅ How to make a change (add a method, test it)
- ✅ How to debug (traces, print statements, repo checks)
- ✅ Where to find examples (the code itself)

**Next:** Read [docs/examples/API_PATTERN_TEMPLATE.md](../examples/API_PATTERN_TEMPLATE.md) to learn how to add a whole new entity from scratch.

**Questions?** Check [QUICKSTART.md](QUICKSTART.md) — it's a cheat sheet.
