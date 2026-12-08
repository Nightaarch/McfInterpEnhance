# McfInterpEnhance

A lightweight Minecraft Java **26.3** (datapack format `121.0`) `mcfunction` interpreter, static validator, sparse 3D block world simulator, and **dshtui-style flexible TUI** built on [Textual](https://textual.textualize.io/).

## Quick Start

Install dependencies:

```bash
pip install textual
```

Launch the **Flexible Tiled TUI** (defaults to `examples/demo_26_3` when no path is passed):

```bash
python -m src.tui examples/demo_26_3
python -m src.tui ../demo/dist/demo_26_3.zip
```

Run headless **Minecraft 26.3 static validation**:

```bash
python -m src.tui --validate examples/demo_26_3
```

## Key Features & Panes

1. **Console & Chat** (top-left): Native **inline clickable `click_event`** text spans directly inside the chat log (plus `hover_event` tooltips), context-aware **command autocompletion** (`Tab` + candidate popup + ghost suggester), and command history (`Up`/`Down`).
2. **MC 26.3 Dialog Modal** (`dialog show` / `click_event` `show_dialog`): Full interactive screen supporting `notice`, `confirmation`, `multi_action`, `dialog_list`, `server_links`, and all 4 inputs (`text`, `boolean`, `single_option`, `number_range`).
3. **World Block Slicer** (top-right): Sparse 3D world slice viewer with `XZ@Y`, `XY@Z`, and `ZY@X` axes (`v`), slice stepping (`PageUp`/`PageDown` or `[`/`]`), chunk boundary rulers, chunk jumper (`c`), and auto-fit (`a`).
4. **Scoreboard Variables** (bottom-left): Live `(Objective, Holder, Value, Δ)` table with instant filter.
5. **NBT / World Inspector** (bottom-right): Collapsible tree for `storage` (chunked preview for 8M-element heaps), chunk-grouped placed blocks & NBT, player entity, `schedule` queue, and active `posteffects`.

## Layout & Keyboard Shortcuts

- **Show / Hide Panes**: Top pane pill bar, `Ctrl+B` (toggle right side panel), or `:panel <toggle|show|hide> <console|world|scoreboard|nbt|side|all>`
- **Resize Splits**: Drag `│` / `─` splitters with mouse, `Ctrl+Arrow` keys, or `:panel ratio <col> [left_row] [right_row]`
- **Zoom Pane**: `F9` or `:panel zoom [pane|off]`, `:panel reset` to restore default 2×2 split
- **Simulation**: `F1` Reload, `F2`/`F3` Tick `+1`/`+10`, `F4` AutoTick, `F5` Validate 26.3, `Tab` Complete, `Ctrl+Q` Quit
