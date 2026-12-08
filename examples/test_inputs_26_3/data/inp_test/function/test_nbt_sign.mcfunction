# Mode #2b: Read Oak Sign front_text line 0 at (4, 65, 0) & verify char_at
function inp_test:setup_fixtures
scoreboard players set r0 vm_regs 4
scoreboard players set r1 vm_regs 65
scoreboard players set r2 vm_regs 0
scoreboard players set r3 vm_regs 0
function std:input/read_sign
scoreboard players operation sign_len inp_res = rax vm_regs
scoreboard players set r0 vm_regs 0
function std:input/char_at
scoreboard players operation sign_first inp_res = rax vm_regs
scoreboard players operation r0 vm_regs = sign_len inp_res
scoreboard players remove r0 vm_regs 1
function std:input/char_at
scoreboard players operation sign_last inp_res = rax vm_regs
tellraw @a ["",{"text":"[NBT Sign] len=","color":"aqua"},{"score":{"name":"sign_len","objective":"inp_res"},"color":"yellow"},{"text":" text=","color":"gray"},{"storage":"std:vm","nbt":"input.text","interpret":true,"color":"green"}]
