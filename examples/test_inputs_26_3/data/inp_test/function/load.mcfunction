# Initialize VM, input subsystem, scoreboard telemetry, world fixtures, and chat UI
function std:init_vm
function std:input/init
scoreboard objectives add inp_res dummy
scoreboard players set nbt_len inp_res 0
scoreboard players set nbt_first inp_res 0
scoreboard players set nbt_last inp_res 0
scoreboard players set sign_len inp_res 0
scoreboard players set kb_len inp_res 0
scoreboard players set kb_first inp_res 0
scoreboard players set kb_last inp_res 0
scoreboard players set kb_ready inp_res 0
scoreboard players set dlg_len inp_res 0
scoreboard players set dlg_first inp_res 0
scoreboard players set dlg_last inp_res 0
scoreboard players set dlg_ready inp_res 0
scoreboard players set ply_keys inp_res 0
scoreboard players set ply_slot inp_res 0
scoreboard players set ply_yaw inp_res 0
scoreboard players set ply_pitch inp_res 0

function inp_test:setup_fixtures

tellraw @a ["",{"text":"=== MC 26.3 4-Input Full-ASCII Test === ","color":"gold","bold":true},{"text":"[#2 Lectern]","color":"aqua","click_event":{"action":"run_command","command":"/function inp_test:test_nbt_lectern"}},{"text":" "},{"text":"[#2 Sign]","color":"yellow","click_event":{"action":"run_command","command":"/function inp_test:test_nbt_sign"}},{"text":" "},{"text":"[#3 Keyboard]","color":"green","click_event":{"action":"run_command","command":"/function inp_test:open_keyboard"}},{"text":" "},{"text":"[#4 Dialog]","color":"light_purple","click_event":{"action":"run_command","command":"/function inp_test:open_dialog"}},{"text":" "},{"text":"[#5 Player]","color":"blue","click_event":{"action":"run_command","command":"/function inp_test:test_player"}}]
