---
title: "Complete Example: Pong (the LEGO proof)"
category: example
audience: [developer, agent]
related:
  - ../core/ARCHITECTURE.md
  - ../core/CONTRACTS_GUIDE.md
agent_priority: low
---

# Pong — the LEGO proof

A working game built from interchangeable parts. Everything described here
exists in `games/` and is tested in `tests/test_pong.py`.

```
games/
├── contracts.py            # PongInput, PongState (Pydantic)
├── engine.py               # PongEngine — pure step logic
├── keyboard_adapter.py     # Flet key events -> PongInput
├── mock_neural_adapter.py  # rule-based "AI" -> PongInput
└── view.py                 # Flet window: adapter -> engine -> render
```

Run it: `flet run games/view.py` (W/S moves the left paddle, Arrow Up/Down the right).

## The idea

```
adapter.get_input(state) -> PongInput -> engine.step() -> PongState -> view renders
```

Anything that can produce a `PongInput` can drive the engine. Anything that can
read a `PongState` can display it. The engine imports nothing from `flexkit`,
Flet, or a database, so it runs in a plain test.

## The plugs — `games/contracts.py`

```python
class PongInput(BaseModel):
    left_up: bool = False
    left_down: bool = False
    right_up: bool = False
    right_down: bool = False

class PongState(BaseModel):
    ball_x: float = 400.0; ball_y: float = 300.0
    ball_dx: float = 4.0;  ball_dy: float = 3.0
    left_y: float = 260.0; right_y: float = 260.0
    left_score: int = 0;   right_score: int = 0
    width: int = 800; height: int = 600
    paddle_w: int = 12; paddle_h: int = 80; ball_size: int = 12
```

Plain Pydantic models, one for what goes in and one for what comes out. State is
immutable by convention: the engine returns a new copy each tick.

## The engine — `games/engine.py`

```python
engine = PongEngine()                 # or PongEngine(PongState(left_y=200))
state = engine.step(PongInput(left_up=True))
engine.state                          # latest state
```

`step()` moves the paddles (clamped to the field, `PADDLE_SPEED = 7.0`), then
moves the ball, bounces it off walls and paddles, and scores when it leaves the
field (the ball resets to the centre). No I/O, no clock: same input, same output.

## The adapters

Both expose `get_input(state=None) -> PongInput`, so they are interchangeable.

**`KeyboardAdapter`** tracks which keys Flet reported. Bind `adapter.on_key` to
`page.on_keyboard_event`; each tick the view calls `get_input()`.

**`MockNeuralAdapter(dead_zone=20)`** compares the ball's centre with the right
paddle's centre and presses up/down when they differ by more than the dead zone.
It stands in for a trained model: a real one would replace the body of
`get_input()` with `model.predict(state)` and keep the same signature.

## The view — `games/view.py`

```python
adapter = KeyboardAdapter()
# adapter = MockNeuralAdapter()      # <- swap this one line for AI control
...
async def loop():
    while True:
        inp = adapter.get_input(engine.state)
        _render(stack, engine.step(inp))
        page.update()
        await asyncio.sleep(1 / 60)
```

Engine and view never change when the driver does.

## Testing without Flet — `tests/test_pong.py`

Because the engine is pure, tests drive it directly:

```python
def test_ball_bounces_off_top_wall():
    engine = PongEngine(PongState(ball_y=0, ball_dy=-3))
    assert engine.step(PongInput()).ball_dy == 3

def test_engine_runs_with_mock_neural_adapter_no_engine_changes():
    engine, adapter = PongEngine(), MockNeuralAdapter()
    for _ in range(60):
        engine.step(adapter.get_input(engine.state))
```

The suite covers paddle motion and clamping, ball movement, wall and paddle
bounces, scoring, both adapters, and the same engine run under each adapter.

## Known limits

- `MockNeuralAdapter` only drives the right paddle. Swapping it in leaves the
  left paddle with no input.
- `KeyboardAdapter` has no key-up handling: the view never calls `clear_held()`,
  so keys stay latched once pressed. Call `clear_held()` after each tick if your
  platform needs release semantics.
- Pong is a standalone demo under `games/`. It is not mounted in the API and is
  not part of the installable `flexkit` package.

## Taking it further

These are not built; each is one new plug rather than an engine change.

- **Replay:** an adapter that reads recorded `PongInput`s from a file.
- **API control:** a route that accepts a `PongInput` and returns the next
  `PongState` (follow `docs/guides/API_DEVELOPMENT.md`).
- **Training:** loop `engine.step()` with a model as the adapter and score
  `PongState` for reward, with no window needed.
