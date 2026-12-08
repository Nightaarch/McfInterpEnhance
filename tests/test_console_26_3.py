# -*- coding: utf-8 -*-
"""Minecraft 26.3 控制台模拟器、补全器、Dialog 弹窗与 dshtui 灵活分屏 TUI 测试套件。"""
from __future__ import annotations

import asyncio
import gzip
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from textual.widgets import Button, Checkbox, DataTable, Input, OptionList, Select, Static, Tree

from src import BlockWorld, ConsoleSession, Interpreter, load_bundle, validate_datapack
from src.completer import complete_command
from src.tui import McDialogScreen, McfConsoleApp, SpeedModalScreen, SpeedSlider

ROOT = Path(__file__).resolve().parents[1]
DEMO_26_3 = ROOT / 'examples' / 'demo_26_3'
TEST_INPUTS_26_3 = ROOT / 'examples' / 'test_inputs_26_3'
CALC_26_3 = ROOT / 'examples' / 'calc_26_3'
TINYSTORIES_ZIP = ROOT.parent / 'mc-tinylm' / 'dist' / 'mc_tinystories_30k.zip'


class Console263Tests(unittest.TestCase):
    def test_backwards_compatible_core_api(self) -> None:
        vm = Interpreter({})
        vm.score.set('alpha', 42)
        self.assertEqual(vm.score.get('alpha'), 42)
        vm.score.set('beta', -5, 'custom_obj')
        self.assertEqual(vm.score.get('beta', 'custom_obj'), -5)

    def test_validator_demo_and_broken_pack(self) -> None:
        report = validate_datapack(load_bundle(str(DEMO_26_3)))
        self.assertTrue(report.ok, report.format_text())
        self.assertEqual(len(report.errors), 0)
        self.assertEqual(len(report.warnings), 0)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'pack.mcmeta').write_text(json.dumps({
                'pack': {'pack_format': 61, 'supported_formats': [48, 61], 'description': 'old'}
            }), encoding='utf-8')
            old_dir = p / 'data' / 'bad' / 'functions'
            old_dir.mkdir(parents=True)
            (old_dir / 'main.mcfunction').write_text(
                'tellraw @a {"text":"btn","clickEvent":{"action":"run_command","value":"/say hi"}}\n'
                'function bad:missing_fn\n'
                'execute if predicate bad:no_pred run dialog show @s bad:no_dlg\n',
                encoding='utf-8',
            )
            old_pred_dir = p / 'data' / 'bad' / 'predicate'
            old_pred_dir.mkdir(parents=True)
            (old_pred_dir / 'legacy_in.json').write_text(json.dumps({
                'condition': 'minecraft:entity_properties',
                'entity': 'this',
                'predicate': {'type_specific': {'type': 'minecraft:player', 'input': {'forward': True}}},
            }), encoding='utf-8')
            bad_report = validate_datapack(load_bundle(str(p)))
            codes = {it.code for it in bad_report.issues}
            self.assertIn('PACK_FORMAT_OLD', codes)
            self.assertIn('PACK_SUPPORTED_FORMATS', codes)
            self.assertIn('LEGACY_PLURAL_DIR', codes)
            self.assertIn('DEPRECATED_CLICK_EVENT', codes)
            self.assertIn('DANGLING_FUNCTION', codes)
            self.assertIn('DANGLING_PREDICATE', codes)
            self.assertIn('DANGLING_DIALOG', codes)
            self.assertIn('LEGACY_PREDICATE_CONDITION', codes)
            self.assertIn('LEGACY_PREDICATE_TYPE_SPECIFIC', codes)

    def test_block_world_slicing_chunks_and_clone(self) -> None:
        w = BlockWorld()
        w.fill(14, 64, 1, 17, 66, 3, 'minecraft:stone_bricks', 'hollow')
        self.assertEqual(w.populated_chunks(), [(0, 0), (1, 0)])
        self.assertEqual(w.populated_slices('XZ'), [64, 65, 66])
        self.assertIsNone(w.get_block(15, 65, 2))
        self.assertEqual(w.get_block(14, 64, 1).block_id, 'minecraft:stone_bricks')

        w.setblock(16, 65, 2, 'minecraft:lectern{Book:{id:"minecraft:writable_book"}}')
        self.assertEqual(w.get_nbt(16, 65, 2, 'Book.id'), 'minecraft:writable_book')

        grid_xz = w.slice_grid('XZ', 65, 14, 17, 1, 3)
        self.assertEqual(len(grid_xz), 3)
        self.assertEqual(len(grid_xz[0]), 4)
        self.assertEqual(grid_xz[1][2].block_id, 'minecraft:lectern')

        w.clone(14, 64, 1, 17, 66, 3, 30, 64, 1, 'masked')
        self.assertEqual(w.get_block(32, 65, 2).block_id, 'minecraft:lectern')

    def test_command_completer(self) -> None:
        session = ConsoleSession(str(DEMO_26_3))
        off, items = complete_command('/func', session)
        self.assertEqual(off, 1)
        self.assertEqual(items[0][0], 'function')

        off, items = complete_command('/function demo:bui', session)
        self.assertEqual(items[0][0], 'demo:build_house')

        off, items = complete_command('/scoreboard players set @s demo_', session)
        self.assertTrue(any(c == 'demo_score' for c, _ in items))

        off, items = complete_command('/data get storage demo:cfg m', session)
        self.assertTrue(any(c == 'mode' for c, _ in items))

        off, items = complete_command('/dialog show @s demo:', session)
        self.assertEqual(items[0][0], 'demo:builder')

        off, items = complete_command('/execute if score #houses demo_score matches 1 run func', session)
        self.assertEqual(items[0][0], 'function')

        off, items = complete_command(':panel hide w', session)
        self.assertEqual(items[0][0], 'world')

    def test_demo_26_3_commands_and_tick_loop(self) -> None:
        session = ConsoleSession(str(DEMO_26_3))
        self.assertEqual(len(session.latest_buttons), 5)
        self.assertEqual(session.latest_buttons[0].action, 'run_command')
        self.assertEqual(session.latest_buttons[0].command, '/function demo:build_house')
        self.assertEqual(session.latest_buttons[4].action, 'show_dialog')
        self.assertEqual(session.latest_buttons[4].dialog, 'demo:builder')

        session.execute_command('/function demo:build_house')
        self.assertEqual(session.world.populated_chunks(), [(0, 0), (1, 0)])
        self.assertEqual(session.world.get_block(14, 65, 4).block_id, 'minecraft:lectern')
        self.assertEqual(session.world.get_block(17, 65, 6).block_id, 'minecraft:straw_bed')
        self.assertEqual(session.vm.store.get('demo:world', 'last_build'), 'cabin_26_3')

        session.step_tick(5)
        self.assertEqual(session.vm.score.get('#ticks', 'demo_tick'), 5)
        self.assertEqual(session.world.get_block(16, 65, 2).props.get('lit'), 'true')

        session.execute_command('/function demo:roll_compute')
        roll = session.vm.score.get('@s', 'demo_score')
        self.assertTrue(10 <= roll <= 99, f'Unexpected roll={roll}')

        session.execute_command('/function demo:toggle_shader')
        self.assertEqual(session.active_posteffects, ['minecraft:creeper'])
        session.execute_command('/function demo:toggle_shader')
        self.assertEqual(session.active_posteffects, [])

        session.execute_command('/function demo:check_slots')
        self.assertEqual(session.vm.score.get('@s', 'demo_slots'), 3)

        session.execute_command('/give @s minecraft:apple 150')
        self.assertTrue(any(ev.kind == 'error' and '150' in ev.text for ev in session.chat_history))

        session.execute_command('/trigger demo_trigger set 7')
        self.assertEqual(session.vm.score.get('@s', 'demo_trigger'), 7)

    def test_tinystories_26_3_keyboard_tui_inline_click(self) -> None:
        if not TINYSTORIES_ZIP.is_file():
            self.skipTest(f'Missing {TINYSTORIES_ZIP}')

        async def _click_lbl(pilot, app: McfConsoleApp, lbl: str) -> None:
            w = next(x for x in reversed(list(app.query('#console-log Static'))) if lbl in str(x.render()))
            lines = w.render().wrap(w.content_size.width)
            pos = next((ln.plain.index(lbl) + 1, yi) for yi, ln in enumerate(lines) if lbl in ln.plain)
            await pilot.click(f'#{w.id}', offset=pos)
            await pilot.pause()

        async def _run() -> None:
            session = ConsoleSession(str(TINYSTORIES_ZIP))
            self.assertTrue(session.validation.ok, session.validation.format_text())
            app = McfConsoleApp(session)
            async with app.run_test(size=(160, 48)) as pilot:
                await pilot.pause()
                # Real mouse clicks across all 3 layers (no manual action_tick_one)
                await _click_lbl(pilot, app, '[Keyboard]')
                for lbl in ('[h]', '[i]', '[SPC]', '[SHF]', '[A]', '[shf]', '[SYM]', '["]', '[\\]', "[']", '[ABC]', '[BS]', '[OK]'):
                    await _click_lbl(pilot, app, lbl)

                self.assertEqual(session.vm.store.get('std:vm', 'input.text'), 'hi A"\\')
                self.assertTrue(any('[Prompt] hi A"\\' in ev.text for ev in session.chat_history))
                self.assertFalse(any('not enabled' in ev.text for ev in session.chat_history))

                # Also verify reopening via command & closing with [X] while AutoTick is ON
                cmd_in = app.query_one('#cmd-input', Input)
                cmd_in.focus()
                await pilot.press(*list('/function tinystory:keyboard'))
                await pilot.press('enter')
                await pilot.pause()
                app.action_toggle_autotick()
                await pilot.pause()
                for lbl in ('[a]', '[b]', '[X]'):
                    await _click_lbl(pilot, app, lbl)
                app.action_toggle_autotick()
                await pilot.pause()
                self.assertEqual(session.vm.score.get('input_open', 'vm_regs'), 0)
                self.assertEqual(session.vm.store.get('std:vm', 'input.chars'), ['a', 'b'])
                self.assertFalse(any('not enabled' in ev.text for ev in session.chat_history))

        asyncio.run(_run())

    def test_tui_inline_click_dialog_autocomplete_and_dshtui_layout(self) -> None:
        async def _run() -> None:
            session = ConsoleSession(str(DEMO_26_3))
            app = McfConsoleApp(session)
            async with app.run_test(size=(150, 44)) as pilot:
                await pilot.pause()

                table = app.query_one('#score-table', DataTable)
                tree = app.query_one('#nbt-tree', Tree)
                cmd_in = app.query_one('#cmd-input', Input)
                ac_list = app.query_one('#cmd-complete', OptionList)
                self.assertGreater(table.row_count, 0)
                self.assertGreater(len(tree.root.children), 0)

                # 1. Inline chat click directly on [Build House] inside #chat-msg-1 in #console-log
                menu_w = next(
                    w for w in app.query('#console-log Static')
                    if '[Build House]' in str(w.render())
                )
                plain_menu = str(menu_w.render())
                bh_x = plain_menu.index('[Build House]') + 2
                await pilot.click(f'#{menu_w.id}', offset=(bh_x, 0))
                await pilot.pause()
                self.assertEqual(len(session.world.blocks), 250)

                # 2. Inline click on [Dialog] (wrapped onto row 1) -> opens MC 26.3 McDialogScreen
                wrapped_lines = menu_w.render().wrap(menu_w.content_size.width)
                dlg_pos = next(
                    (ln.plain.index('[Dialog]') + 2, yi)
                    for yi, ln in enumerate(wrapped_lines)
                    if '[Dialog]' in ln.plain
                )
                await pilot.click(f'#{menu_w.id}', offset=dlg_pos)
                await pilot.pause()
                self.assertIsInstance(app.screen, McDialogScreen)
                app.screen.query_one('#dlg-txt-title', Input).value = 'SkyTower'
                app.screen.query_one('#dlg-sel-block', Select).value = 'minecraft:gold_block'
                app.screen.query_one('#dlg-bool-lit', Checkbox).value = False
                await pilot.click('#dlg-inc-height')  # 3 -> 4
                await pilot.pause()
                await pilot.click('#dlg-act-yes')
                await pilot.pause()
                self.assertNotIsInstance(app.screen, McDialogScreen)
                self.assertEqual(session.vm.store.get('demo:dialog_cfg', 'title'), 'SkyTower')
                self.assertEqual(session.vm.store.get('demo:dialog_cfg', 'block'), 'minecraft:gold_block')
                self.assertEqual(session.vm.store.get('demo:dialog_cfg', 'height'), 4)
                self.assertEqual(session.world.get_block(20, 65, 4).block_id, 'minecraft:gold_block')

                # 3. Context-aware Tab command completion in #cmd-input
                cmd_in.focus()
                await pilot.press(*list('/function demo:ro'))
                await pilot.pause()
                self.assertTrue(ac_list.display)
                await pilot.press('tab')
                await pilot.pause()
                self.assertEqual(cmd_in.value.strip(), '/function demo:roll_compute')
                await pilot.press('enter')
                await pilot.pause()
                self.assertTrue(10 <= session.vm.score.get('@s', 'demo_score') <= 99)

                # 4. dshtui-style resize / hide / show / zoom controls
                await pilot.press('ctrl+right')
                await pilot.pause()
                self.assertGreater(app.col_ratio, 0.50)

                await pilot.press('ctrl+b')  # hide right side panel (world + nbt)
                await pilot.pause()
                self.assertFalse(app.visible_panes['world'])
                self.assertFalse(app.visible_panes['nbt'])
                self.assertFalse(app.query_one('#col-right').display)

                await pilot.press('ctrl+b')  # restore right side panel
                await pilot.pause()
                self.assertTrue(app.visible_panes['world'])
                self.assertTrue(app.query_one('#col-right').display)

                # :panel commands: zoom & ratio & reset
                cmd_in.focus()
                await pilot.press(*list(':panel zoom world'))
                await pilot.press('enter')
                await pilot.pause()
                self.assertEqual(app.zoom_pane, 'world')
                self.assertFalse(app.query_one('#col-left').display)

                # Unzoom via F9 (global binding even while console is hidden), then :panel reset
                await pilot.press('f9')
                await pilot.pause()
                self.assertIsNone(app.zoom_pane)
                self.assertTrue(app.query_one('#col-left').display)

                cmd_in.focus()
                await pilot.press(*list(':panel reset'))
                await pilot.press('enter')
                await pilot.pause()
                self.assertIsNone(app.zoom_pane)
                self.assertEqual(app.col_ratio, 0.50)

        asyncio.run(_run())

    def test_four_inputs_26_3_full_ascii(self) -> None:
        all_printable = ''.join(chr(c) for c in range(32, 127))

        async def _run() -> None:
            session = ConsoleSession(str(TEST_INPUTS_26_3))
            self.assertTrue(session.validation.ok, session.validation.format_text())
            self.assertEqual(len(session.validation.errors), 0)
            self.assertEqual(len(session.validation.warnings), 0)

            # #2a NBT Lectern (all 95 printable ASCII 32..126 placed by inp_test:load)
            session.execute_command('/function inp_test:test_nbt_lectern')
            self.assertEqual(session.vm.store.get('std:vm', 'input.text'), all_printable)
            self.assertEqual(session.vm.score.get('nbt_len', 'inp_res'), 95)
            self.assertEqual(session.vm.score.get('nbt_first', 'inp_res'), 32)
            self.assertEqual(session.vm.score.get('nbt_last', 'inp_res'), 126)

            # #2b NBT Oak Sign symbols + quotes/backslash
            session.execute_command('/function inp_test:test_nbt_sign')
            self.assertEqual(session.vm.store.get('std:vm', 'input.text'), '"\'\\!@#$%^&*()_+-=[]{}|;:,.<>?/~`')
            self.assertEqual(session.vm.score.get('sign_len', 'inp_res'), 32)

            # #2c/2d Held Book & Quill + Held Item custom_name
            session.player_entity['SelectedItem'] = {
                'id': 'minecraft:writable_book',
                'count': 1,
                'components': {
                    'minecraft:writable_book_content': {'pages': [{'raw': all_printable + '\t\n'}]},
                    'minecraft:custom_name': 'Item"\'\\~`',
                },
            }
            session.execute_command('/function inp_test:test_nbt_held')
            self.assertEqual(session.vm.score.get('book_len', 'inp_res'), 97)
            self.assertEqual(session.vm.score.get('item_len', 'inp_res'), 9)
            self.assertEqual(session.vm.store.get('std:vm', 'input.text'), 'Item"\'\\~`')

            # #5 Real-time player input
            session.player_input.update({'forward': True, 'jump': True, 'sprint': True})
            session.player_entity['SelectedItemSlot'] = 4
            session.player_entity['Rotation'] = [123.45, -15.25]
            session.execute_command('/function inp_test:test_player')
            self.assertEqual(session.vm.score.get('ply_keys', 'inp_res'), 1 + 16 + 64)
            self.assertEqual(session.vm.score.get('ply_slot', 'inp_res'), 4)
            self.assertEqual(session.vm.score.get('ply_yaw', 'inp_res'), 12345)
            self.assertEqual(session.vm.score.get('ply_pitch', 'inp_res'), -1525)

            # TUI: #3 Virtual Keyboard (3 layers + [SYM] + every printable ASCII 32..126) & #4 Dialog
            app = McfConsoleApp(session)
            async with app.run_test(size=(160, 48)) as pilot:
                await pilot.pause()

                # Simulate stale std_input_kb=13 before opening keyboard; must NOT submit/close on first tick
                session.vm.score.set('@s', 13, 'std_input_kb')
                kb_open_btn = max(i for i, b in enumerate(app._chat_actions) if b.label == '[#3 Keyboard]')
                app.action_chat_click(kb_open_btn)
                await pilot.pause()
                app.action_tick_one()
                await pilot.pause()
                self.assertEqual(session.vm.score.get('input_open', 'vm_regs'), 1)
                self.assertEqual(session.vm.score.get('kb_ready', 'inp_res'), 0)

                # Switch to Symbols layer via [SYM], click ["] [\] ['], return to ABC, check every ASCII char
                for lbl in ('[SYM]', '["]', '[\\]', "[']"):
                    gid = max(i for i, b in enumerate(app._chat_actions) if b.label == lbl)
                    app.action_chat_click(gid)
                    await pilot.pause()
                    app.action_tick_one()
                    await pilot.pause()
                ok_id = max(i for i, b in enumerate(app._chat_actions) if b.label == '[OK]')
                app.action_chat_click(ok_id)
                await pilot.pause()
                app.action_tick_one()
                await pilot.pause()
                self.assertEqual(session.vm.store.get('std:vm', 'input.text'), '"\\\'')
                self.assertEqual(session.vm.score.get('kb_ready', 'inp_res'), 1)
                self.assertFalse(session.vm.score.is_enabled('@s', 'std_input_kb'))

                # Now send ALL 95 printable ASCII characters (32..126) via #3 Keyboard trigger/tick loop
                app.action_chat_click(kb_open_btn)
                await pilot.pause()
                for code in range(32, 127):
                    session.execute_command(f'/trigger std_input_kb set {code}')
                    session.step_tick(1)
                session.execute_command('/trigger std_input_kb set 13')
                session.step_tick(1)
                self.assertEqual(session.vm.store.get('std:vm', 'input.text'), all_printable)
                self.assertEqual(session.vm.score.get('kb_len', 'inp_res'), 95)
                self.assertEqual(session.vm.score.get('kb_first', 'inp_res'), 32)
                self.assertEqual(session.vm.score.get('kb_last', 'inp_res'), 126)

                # #4 Native Dialog opened via inline menu click, filled with ALL 95 printable ASCII 32..126
                dlg_open_btn = max(i for i, b in enumerate(app._chat_actions) if b.label == '[#4 Dialog]')
                app.action_chat_click(dlg_open_btn)
                await pilot.pause()
                self.assertIsInstance(app.screen, McDialogScreen)
                app.screen.query_one('#dlg-txt-text', Input).value = all_printable
                await pilot.click('#dlg-act-ok')
                await pilot.pause()
                self.assertNotIsInstance(app.screen, McDialogScreen)
                app.action_tick_one()
                await pilot.pause()
                self.assertEqual(session.vm.store.get('std:vm', 'input.text'), all_printable)
                self.assertEqual(session.vm.score.get('dlg_ready', 'inp_res'), 1)
                self.assertEqual(session.vm.score.get('dlg_len', 'inp_res'), 95)
                self.assertEqual(session.vm.score.get('dlg_first', 'inp_res'), 32)
                self.assertEqual(session.vm.score.get('dlg_last', 'inp_res'), 126)

        asyncio.run(_run())

    def test_click_event_autotick_inheritance_and_reload(self) -> None:
        async def _click_label(pilot, app: McfConsoleApp, lbl: str) -> None:
            w = next(x for x in reversed(list(app.query('#console-log Static'))) if lbl in str(x.render()))
            lines = w.render().wrap(w.content_size.width)
            pos = next(
                ((ln.plain.index(lbl) + 1, yi) for yi, ln in enumerate(lines) if lbl in ln.plain),
                None,
            )
            if pos is None:
                part = lbl.split()[0]
                pos = next((ln.plain.index(part) + 1, yi) for yi, ln in enumerate(lines) if part in ln.plain)
            await pilot.click(f'#{w.id}', offset=pos)
            await pilot.pause()

        async def _run() -> None:
            # 1. Real mouse clicks on calc_26_3 keypad WITHOUT manual ticks
            if CALC_26_3.is_dir():
                calc_session = ConsoleSession(str(CALC_26_3))
                app = McfConsoleApp(calc_session)
                async with app.run_test(size=(150, 44)) as pilot:
                    await pilot.pause()
                    for lbl in ('[Open Keypad]', '[1]', '[2]', '[+]', '[3]', '[4]', '[=]'):
                        await _click_label(pilot, app, lbl)
                    self.assertEqual(calc_session.vm.score.get('ans', 'calc_reg'), 46)

                    # Test :reload doesn't hit DuplicateIds on #console-log chat-msg-* widgets
                    cmd_in = app.query_one('#cmd-input', Input)
                    cmd_in.focus()
                    await pilot.press(*list(':reload'))
                    await pilot.press('enter')
                    await pilot.pause()
                    await _click_label(pilot, app, '[Open Keypad]')
                    self.assertTrue(any('[0]' in str(w.render()) for w in app.query('#console-log Static')))

            # 2. Real mouse clicks on test_inputs_26_3 keyboard WITHOUT manual ticks
            inp_session = ConsoleSession(str(TEST_INPUTS_26_3))
            app2 = McfConsoleApp(inp_session)
            async with app2.run_test(size=(150, 44)) as pilot:
                await pilot.pause()
                for lbl in ('[#3 Keyboard]', '[q]', '[w]', '[OK]'):
                    await _click_label(pilot, app2, lbl)
                self.assertEqual(inp_session.vm.store.get('std:vm', 'input.text'), 'qw')

                # 3. Array inheritance + minecraft: prefix + suggest_command + copy_to_clipboard + change_page + @a inside text
                inp_session.execute_command(
                    'tellraw @a [{"text":"Click ","color":"green","click_event":{"action":"minecraft:run_command","command":"/say inherited"}},{"text":"@a"}]'
                )
                inp_session.execute_command(
                    'tellraw @a ["",{"text":"[Suggest]","click_event":{"action":"suggest_command","command":"/help"}},{"text":" "},{"text":"[Copy]","click_event":{"action":"copy_to_clipboard","value":"copied_ok"}},{"text":" "},{"text":"[Page]","click_event":{"action":"change_page","page":3}}]'
                )
                app2.refresh_all()
                await pilot.pause()

                click_w = next(
                    x for x in reversed(list(app2.query('#console-log Static')))
                    if str(x.render()).strip() == 'Click @a'
                )
                click_w.scroll_visible(animate=False)
                await pilot.pause()
                await pilot.click(f'#{click_w.id}', offset=(6, 0))
                await pilot.pause()
                self.assertTrue(any('[@s] inherited' in ev.text for ev in inp_session.chat_history))

                await _click_label(pilot, app2, '[Page]')
                self.assertTrue(any('Change book page: 3' in ev.text for ev in inp_session.chat_history))

                await _click_label(pilot, app2, '[Suggest]')
                self.assertEqual(app2.query_one('#cmd-input', Input).value, '/help')

                await _click_label(pilot, app2, '[Copy]')
                self.assertTrue(any('Copied to clipboard: copied_ok' in ev.text for ev in inp_session.chat_history))

        asyncio.run(_run())

    def test_speed_slider_modal_and_ultrafast_effect(self) -> None:
        async def _run() -> None:
            session = ConsoleSession(str(DEMO_26_3))
            app = McfConsoleApp(session)
            async with app.run_test(size=(150, 44)) as pilot:
                await pilot.pause()

                # Top menu bar has Speed button; click opens floating SpeedModalScreen
                speed_btn = app.query_one('#pane-btn-speed', Button)
                self.assertIn('Speed: 1x', str(speed_btn.label))
                await pilot.click('#pane-btn-speed')
                await pilot.pause()
                self.assertIsInstance(app.screen, SpeedModalScreen)

                scr = app.screen
                slider = scr.query_one('#speed-slider', SpeedSlider)
                self.assertEqual(slider.value_idx, 2)
                self.assertFalse(scr.is_ultrafast)

                # Drag slider to rightmost edge -> reaches ULTRAFAST (index 8, 64x)
                await pilot.click('#speed-slider', offset=(max(10, slider.size.width - 2), 1))
                await pilot.pause(0.15)
                self.assertEqual(slider.value_idx, 8)
                self.assertTrue(slider.is_ultrafast)
                self.assertTrue(scr.is_ultrafast)
                self.assertGreater(scr._phase, 0)
                banner_txt = str(scr.query_one('#speed-banner', Static).render())
                self.assertIn('U L T R A F A S T', banner_txt)
                self.assertEqual(scr.query_one('#speed-card').styles.border_top[0], 'double')

                # Apply -> updates session multiplier, ticks/step, cmd_cap, and shimmers top button
                await pilot.click('#speed-apply')
                await pilot.pause(0.15)
                self.assertNotIsInstance(app.screen, SpeedModalScreen)
                self.assertEqual(app.speed_idx, 8)
                self.assertEqual(session.speed_multiplier, 64.0)
                self.assertEqual(session.ticks_per_step, 64)
                self.assertEqual(session.max_commands_per_tick, 10_000_000)
                self.assertIn('ULTRAFAST', str(app.query_one('#pane-btn-speed', Button).label))
                self.assertGreater(app._ultra_phase, 0)

                # Step via AutoTick uses speed batch (64 ticks per step)
                t0 = session.tick
                app.action_toggle_autotick()
                await pilot.pause(0.12)
                app.action_toggle_autotick()
                self.assertGreaterEqual(session.tick - t0, 64)

                # Meta command :speed 1 restores normal mode and stops ULTRAFAST shimmer
                cmd_in = app.query_one('#cmd-input', Input)
                cmd_in.focus()
                await pilot.press(*list(':speed 1'))
                await pilot.press('enter')
                await pilot.pause()
                self.assertEqual(app.speed_idx, 2)
                self.assertEqual(session.speed_multiplier, 1.0)
                self.assertIsNone(app._ultra_timer)
                self.assertIn('Speed: 1x', str(app.query_one('#pane-btn-speed', Button).label))

                # Meta command :speed max activates ULTRAFAST
                await pilot.press(*list(':speed max'))
                await pilot.press('enter')
                await pilot.pause()
                self.assertEqual(app.speed_idx, 8)
                self.assertIsNotNone(app._ultra_timer)

        asyncio.run(_run())

    def test_nbt_structure_place_template_and_validation(self) -> None:
        def _pack_tag_str(s: str) -> bytes:
            b = s.encode('utf-8')
            return struct.pack('>H', len(b)) + b

        def _pack_named(tid: int, name: str, payload: bytes) -> bytes:
            return bytes([tid]) + _pack_tag_str(name) + payload

        def _pack_int_list(vals: list[int]) -> bytes:
            return bytes([3]) + struct.pack('>i', len(vals)) + b''.join(struct.pack('>i', v) for v in vals)

        def _pack_compound(items: list[tuple[int, str, bytes]]) -> bytes:
            return b''.join(_pack_named(t, n, p) for t, n, p in items) + b'\x00'

        palette_items = [
            _pack_compound([(8, 'Name', _pack_tag_str('minecraft:structure_void'))]),
            _pack_compound([(8, 'Name', _pack_tag_str('minecraft:red_concrete'))]),
            _pack_compound([(8, 'Name', _pack_tag_str('minecraft:chest'))]),
        ]
        palette_payload = bytes([10]) + struct.pack('>i', len(palette_items)) + b''.join(palette_items)

        block_entries = [
            _pack_compound([
                (9, 'pos', _pack_int_list([0, 0, 0])),
                (3, 'state', struct.pack('>i', 0)),
            ]),
            _pack_compound([
                (9, 'pos', _pack_int_list([1, 0, 0])),
                (3, 'state', struct.pack('>i', 1)),
            ]),
            _pack_compound([
                (9, 'pos', _pack_int_list([0, 1, 0])),
                (3, 'state', struct.pack('>i', 2)),
                (10, 'nbt', _pack_compound([(8, 'CustomName', _pack_tag_str('Vault'))])),
            ]),
        ]
        blocks_payload = bytes([10]) + struct.pack('>i', len(block_entries)) + b''.join(block_entries)
        root_payload = _pack_compound([
            (9, 'size', _pack_int_list([2, 2, 1])),
            (9, 'palette', palette_payload),
            (9, 'blocks', blocks_payload),
        ])
        nbt_gz = gzip.compress(b'\x0a' + _pack_tag_str('') + root_payload)

        with tempfile.TemporaryDirectory() as tmp:
            pack_zip = Path(tmp) / 'nbt_demo.zip'
            with zipfile.ZipFile(pack_zip, 'w') as zf:
                zf.writestr('pack.mcmeta', json.dumps({'pack': {'min_format': 82, 'max_format': 200, 'description': 'NBT demo'}}))
                zf.writestr('data/demo/structure/room.nbt', nbt_gz)
                zf.writestr('data/demo/function/build.mcfunction', 'place template demo:room 10 64 20\n')

            bundle = load_bundle(str(pack_zip))
            report = validate_datapack(bundle)
            self.assertTrue(report.ok, report.format_text())
            self.assertEqual(report.structure_count, 1)

            session = ConsoleSession()
            session.load(str(pack_zip))
            session.execute_command('/setblock 10 64 20 minecraft:stone')
            session.execute_command('/function demo:build')

            # structure_void preserves existing stone; red_concrete & chest with NBT are placed
            self.assertEqual(session.world.get_block(10, 64, 20).block_id, 'minecraft:stone')
            self.assertEqual(session.world.get_block(11, 64, 20).block_id, 'minecraft:red_concrete')
            self.assertEqual(session.world.get_nbt(10, 65, 20, 'CustomName'), 'Vault')

            # Omitted coordinates use current execution position (0, 64, 0)
            session.execute_command('/place template demo:room')
            self.assertEqual(session.world.get_block(1, 64, 0).block_id, 'minecraft:red_concrete')

            # Rotation & mirror transforms
            session.execute_command('/place template demo:room 30 64 30 clockwise_90')
            self.assertEqual(session.world.get_block(30, 64, 31).block_id, 'minecraft:red_concrete')
            session.execute_command('/place template demo:room 40 64 40 none front_back')
            self.assertEqual(session.world.get_block(39, 64, 40).block_id, 'minecraft:red_concrete')

            # Tab autocomplete suggests loaded .nbt structures
            _, items = complete_command('/place template ', session)
            self.assertIn('demo:room', [c for c, _ in items])

            # Broken .nbt + dangling template reference trigger STRUCTURE_NBT_PARSE & DANGLING_STRUCTURE
            bad_zip = Path(tmp) / 'bad_nbt.zip'
            with zipfile.ZipFile(bad_zip, 'w') as zf:
                zf.writestr('pack.mcmeta', json.dumps({'pack': {'min_format': 82, 'max_format': 200, 'description': 'Bad NBT'}}))
                zf.writestr('data/bad/structure/corrupt.nbt', b'not-valid-nbt')
                zf.writestr('data/bad/function/fail.mcfunction', 'place template bad:missing 0 0 0\n')
            bad_report = validate_datapack(load_bundle(str(bad_zip)))
            codes = {i.code for i in bad_report.errors}
            self.assertIn('STRUCTURE_NBT_PARSE', codes)
            self.assertIn('DANGLING_STRUCTURE', codes)


if __name__ == '__main__':
    unittest.main(verbosity=2)
