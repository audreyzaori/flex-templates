---
title: "Quickstart Cheat Sheet"
category: guide
audience: [developer, agent]
related:
  - ../core/ARCHITECTURE.md
  - ../core/CONVENTIONS.md
agent_priority: medium
---

# FlexTemplates 2.0 — Quick Start & Cheat Sheet

## The 5-Minute TL;DR

**FlexTemplates 2.0 has three layers that communicate via contracts:**

```
┌─────────────────────────────────────────┐
│ PRESENTATION (Views + API endpoints)    │
│ ↓ sends ActionRequest(action, data)     │
│ ↑ receives ActionResult(success, data)  │
└─────────────────────────────────────────┘

┌─────────────────────────────────────────┐
│ BUSINESS LOGIC (Services)               │
│ ↓ uses Repositories to access data      │
│ ↑ returns ActionResult                  │
└─────────────────────────────────────────┘

┌─────────────────────────────────────────┐
│ DATA ACCESS (Repositories + ORM)        │
│ ↓ queries the database                  │
│ ↑ returns ORM objects                   │
└─────────────────────────────────────────┘
```

**Everything is injected — but there's no DI container class.** `main.py` constructs services
directly and hands them to views via a `props` dict and to FastAPI routes via `Depends`. No
hardcoded imports across layers, no global singletons.

---

## The Three Contracts You Need to Know

### 1. ActionRequest — "I want to do X"

```python
from pydantic import BaseModel
from typing import Any

class ActionRequest(BaseModel):
    action: str                  # What to do
    data: dict[str, Any] = {}    # Parameters
```

**Example:**
```python
ActionRequest(action="create_user", data={"username": "alice", "email": "alice@example.com"})
ActionRequest(action="go_back")
ActionRequest(action="move_paddle", data={"direction": "up"})
```

### 2. ActionResult — "Here's what happened"

```python
class Event(BaseModel):
    type: str                           # What happened
    payload: dict[str, Any] = {}        # Details

class ActionResult(BaseModel):
    success: bool                       # Did it work?
    data: dict[str, Any] = {}           # Result (if success=True)
    events: list[Event] = []            # Notifications for listeners
    error: str | None = None            # Error (if success=False)
```

**Example:**
```python
# Success
ActionResult(
    success=True,
    data={"id": 42, "username": "alice"},
    events=[Event(type="user.created", payload={"id": 42})]
)

# Failure
ActionResult(success=False, error="Username already taken")
```

### 3. Event — "Something happened, here's the news"

```python
class Event(BaseModel):
    type: str                   # Event name
    payload: dict[str, Any] = {}  # Event data
```

Used by services to notify listeners (EventBus pattern).

---

## The Architecture in 5 Lines

```
View sends ActionRequest
  → Service.execute(request)
      → Repository does DB work
      → Service returns ActionResult with data + events
  → View gets ActionResult and updates UI
```

**That's it.** Everything else is plumbing to make this flow efficient, testable, and flexible.

---

## Common Tasks

### Add a new API endpoint

1. **Create a service method** (services/my_service.py)
   ```python
   def execute(self, request: ActionRequest) -> ActionResult:
       if request.action == "do_something":
           result = self.repo.do_something(request.data)
           return ActionResult(success=True, data=result)
   ```

2. **Add the FastAPI route** (api/routes/my_route.py) — a plain function builds the service;
   FastAPI's `Depends` calls it per-request. Stateless services (most of them) build a fresh
   instance every call. Stateful ones (`UserService`, a `StagingService` that holds an in-flight
   unit-of-work between `stage()` and `confirm()`) cache one instance per connection instead —
   see `src/flexkit/api/routes/users.py` for that pattern.
   ```python
   from fastapi import APIRouter, Depends
   from flexkit.database.session import ConnectionRegistry

   router = APIRouter(prefix="/my-thing", tags=["my-thing"])

   def get_service() -> MyService:
       factory = ConnectionRegistry.get()
       return MyService(factory)

   @router.post("")
   def my_endpoint(data: dict, service: MyService = Depends(get_service)):
       result = service.execute(ActionRequest(action="do_something", data=data))
       if not result.success:
           raise HTTPException(400, detail=result.error)
       return result.data
   ```

3. **Drop the file in `src/flexkit/api/routes/`** — auto-discovered at startup, no registration.

### Add a new Flet view

1. **Create the view** (views/my_view.py)
   ```python
   def view(page, props):
       service = props["my_service"]

       def on_click(e):
           result = service.execute(ActionRequest(action="...", data={...}))
           if result.success:
               # update UI
               pass

       return ft.Column([...])
   ```

2. **The router automatically loads it** — `FletRouter` maps `/my_view` → `views/my_view.py`'s
   `view(page, props)` function. Drop the file in `src/flexkit/views/`, no registration needed.

3. **Wire the service into `props`** (`main.py`, once, at startup):
   ```python
   router.set_props_factory(lambda: {
       "my_service": my_service,
       "other_service": other_service,
   })
   ```
   Every view receives whatever this factory returns, plus `params` (URL path params) and
   `query` (query string), added by the router per-navigation.

### Add a service

1. **Create the repository** (repositories/my_repository.py)
   ```python
   from flexkit.core.interfaces import IRepository

   class MyRepository(IRepository):
       def __init__(self, session):
           self.session = session

       def create(self, data: dict):
           # DB work
           obj = MyORM(...)
           self.session.add(obj)
           self.session.commit()
           return obj
   ```

2. **Create the service** (services/my_service.py)
   ```python
   from flexkit.core.interfaces import IService
   from flexkit.contracts.base import ActionRequest, ActionResult

   class MyService(IService):
       def __init__(self, repository, event_bus):
           self.repo = repository
           self.event_bus = event_bus

       def execute(self, request: ActionRequest) -> ActionResult:
           if request.action == "create":
               obj = self.repo.create(request.data)
               self.event_bus.publish(Event(type="my_obj.created", ...))
               return ActionResult(success=True, data={...})
   ```

3. **Wire it in `main.py`** — the one file allowed to name concrete classes:

   ```python
   my_repo = MyRepository(session=factory)
   my_service = MyService(repository=my_repo, event_bus=event_bus)
   ```

### Test a service (no database needed)

```python
# tests/test_my_service.py

from unittest.mock import Mock
from flexkit.services.my_service import MyService
from flexkit.core.events import EventBus
from flexkit.contracts.base import ActionRequest

def test_create_my_obj():
    # Setup — manually wire with mocks
    mock_repo = Mock()
    mock_repo.create.return_value = Mock(id=1, name="test")
    event_bus = EventBus()

    service = MyService(repository=mock_repo, event_bus=event_bus)

    # Execute
    request = ActionRequest(action="create", data={"name": "test"})
    result = service.execute(request)

    # Assert
    assert result.success == True
    assert result.data["id"] == 1
```

---

## File Organization Cheat Sheet

```
src/flexkit/
├── contracts/              # Pydantic models — no imports except pydantic
│   ├── base.py            # ActionRequest, ActionResult, Event
│   ├── user.py            # UserIn, UserOut, UserCreate
│   └── ...
│
├── core/                  # Interfaces + infrastructure
│   ├── interfaces.py      # IService, IRepository, etc. (ABCs)
│   ├── events.py          # EventBus
│   └── patterns.py        # SingletonMeta, Registry
│
├── config/                # Configuration
│   ├── settings.py        # AppConfig (reads env + vault)
│   ├── vault.py           # VaultManager (encrypt/decrypt)
│   └── cli.py             # CLI commands (flex-encrypt, flex-decrypt)
│
├── database/              # ORM setup
│   ├── base.py            # SQLAlchemy Base
│   ├── session.py         # SessionFactory
│   └── migrations/        # Alembic versions
│
├── models/                # SQLAlchemy ORM tables
│   ├── user.py            # User ORM model
│   └── ...
│
├── repositories/          # Data access
│   ├── base.py            # AbstractRepository (generic ABC)
│   ├── user_repository.py # UserRepository
│   └── ...
│
├── services/              # Business logic
│   ├── user_service.py    # UserService
│   ├── navigation_service.py  # NavigationService
│   └── ...
│
├── api/                   # FastAPI layer
│   ├── server.py          # BackendServer (Uvicorn lifecycle)
│   ├── router_registry.py # mount_routes(app, config, packages=[...])
│   └── routes/
│       ├── users.py       # /users endpoints
│       └── ...
│
├── ui/                    # Flet layer
│   ├── adapter.py         # FletNavigationAdapter (binds page to service)
│   ├── error_handler.py   # FletErrorAdapter (shows errors)
│   ├── router.py          # FletRouter(nav_service, views_packages=[...])
│   ├── components/        # LEGO pieces
│   │   ├── base.py        # FlexComponent ABC
│   │   ├── nav_bar.py     # NavBar
│   │   ├── side_bar.py    # SideBar
│   │   └── ...
│   └── layouts/
│       └── st_view.py     # StView (sidebar + navbar + content)
│
└── views/                 # Flet page modules
    ├── home.py            # def view(page, props): ...
    ├── login.py
    └── ...

main.py                    # boot sequence — the only file naming concrete classes
```

---

## The Wiring Pattern (No DI Container)

**Rule: `main.py` is the only file that says concrete class names.** Everything downstream
depends on interfaces (`IService`, `IRepository`) or receives already-built instances.

```python
# main.py — everything gets wired here, by hand, once at startup

factory = SessionFactory(ConnectionRegistry.get())
event_bus = EventBus()

user_repo = UserRepository(factory)
user_service = UserService(factory)
```

**Using it in FastAPI** — a plain function + `Depends`, no framework-specific container:
```python
def get_service() -> UserService:
    factory = ConnectionRegistry.get()
    return UserService(factory)

@router.post("/users")
def create_user(data: dict, service: UserService = Depends(get_service)):
    result = service.execute(ActionRequest(action="create_user", data=data))
    ...
```

**Using it in Flet** — a `props` dict built once and handed to every view:
```python
router.set_props_factory(lambda: {"user_service": user_service, ...})
```

**Using it in tests:**
```python
# Tests wire dependencies manually — no router, no Depends
mock_repo = Mock()
service = UserService(repository=mock_repo, event_bus=EventBus())
```

---

## Pydantic Cheat Sheet

```python
from pydantic import BaseModel, Field
from typing import Any, Optional

# Basic model
class User(BaseModel):
    id: int
    username: str
    email: str

# Optional field
class UpdateUser(BaseModel):
    username: Optional[str] = None
    email: Optional[str] = None

# Default values
class Config(BaseModel):
    debug: bool = False
    port: int = 8080

# Any type (flexible)
class ActionRequest(BaseModel):
    action: str
    data: dict[str, Any] = {}

# Validation
user = User(id=1, username="alice", email="alice@example.com")  # works

try:
    bad_user = User(id="not a number", username="alice", email="alice@example.com")
except ValidationError:
    print("Invalid!")  # Pydantic caught the error

# Convert to dict
user_dict = user.model_dump()

# Parse from dict
user2 = User.model_validate({"id": 1, "username": "bob", "email": "bob@example.com"})
```

---

## Common Patterns

### Pattern 1: Service returns result or error

```python
def execute(self, request: ActionRequest) -> ActionResult:
    try:
        result = self.do_work(request.data)
        return ActionResult(success=True, data=result)
    except ValueError as e:
        return ActionResult(success=False, error=str(e))
```

### Pattern 2: Service publishes events for side effects

```python
def execute(self, request: ActionRequest) -> ActionResult:
    user = self.repo.create(request.data)
    self.event_bus.publish(Event(type="user.created", payload={"id": user.id}))
    return ActionResult(success=True, data={"id": user.id})
```

### Pattern 3: View handles service result

```python
def on_click(e):
    result = service.execute(request)
    if result.success:
        show_success(result.data)
    else:
        show_error(result.error)
```

### Pattern 4: API converts request/response

```python
@router.post("/users")
def create_user(username: str, service: UserService = Depends(get_service)):
    # Convert HTTP input to contract
    request = ActionRequest(action="create_user", data={"username": username})

    # Call service
    result = service.execute(request)

    # Convert contract to HTTP output
    if not result.success:
        raise HTTPException(400, detail=result.error)
    return result.data
```

---

## Key Rules

1. **Services receive ActionRequest, return ActionResult**
2. **Repositories don't know about contracts — they return ORM objects**
3. **Views don't import services directly — they receive via props**
4. **API endpoints don't know about ORM — they use service results**
5. **`main.py` is the only place concrete types are named**
6. **Tests wire dependencies manually — never via the router or `Depends`**
7. **Contracts only import pydantic and stdlib — nothing else**
8. **EventBus is how services notify listeners without coupling**

---

## Debugging Checklist

**Service not getting called?**
- Is it wired in `main.py` (or, for a route, does `get_service()` build it correctly)?
- Is the action name matching? (case sensitive)

**Data shape wrong?**
- Check the contract definition (contracts/*.py)
- Use Pydantic validation: `Model.model_validate(data)` to catch errors early

**Service missing from a view's `props`?**
- Is it in the dict returned by `router.set_props_factory(...)` in `main.py`?
- Check the key name matches what the view reads (`props["my_service"]`)

**Service missing from a FastAPI route?**
- Is the endpoint parameter typed `= Depends(get_service)`?
- Does `get_service()` actually return an instance (not `None`)?

**View not rendering?**
- Is the view function signature `def view(page, props):`?
- Is the view module in `src/flexkit/views/` (or your own package, if you passed
  `views_packages=[...]` to `FletRouter`)?
- Does the filename match the URL? (/login → views/login.py)

**Test failing?**
- Wire manually — don't rely on `main.py`'s wiring or FastAPI's `Depends` in a unit test
- Use `Mock()` from `unittest.mock` for repositories
- Check `ActionRequest.action` name matches service logic

---

## Next Steps

1. **[Read ARCHITECTURE.md](../core/ARCHITECTURE.md)** — System overview and architecture decisions
2. **[Read ADDING_STUFF.md](ADDING_STUFF.md)** — Step-by-step recipes for common tasks
3. **[Read TESTING.md](../reference/TESTING.md)** — How to test, common failures, quick fixes
4. **[Read CONVENTIONS.md](../core/CONVENTIONS.md)** — Naming, structure, and full action reference
