# Mode #2a: Read Lectern book page 0 at (2, 65, 0) & verify char_at on full ASCII
function inp_test:setup_fixtures
scoreboard players set r0 vm_regs 2
scoreboard players set r1 vm_regs 65
scoreboard players set r2 vm_regs 0
scoreboard players set r3 vm_regs 0
function std:input/read_lectern
scoreboard players operation nbt_len inp_res = rax vm_regs
scoreboard players set r0 vm_regs 0
function std:input/char_at
scoreboard players operation nbt_first inp_res = rax vm_regs
scoreboard players operation r0 vm_regs = nbt_len inp_res
scoreboard players remove r0 vm_regs 1
function std:input/char_at
scoreboard players operation nbt_last inp_res = rax vm_regs
tellraw @a ["",{"text":"[NBT Lectern] len=","color":"aqua"},{"score":{"name":"nbt_len","objective":"inp_res"},"color":"yellow"},{"text":" first=","color":"gray"},{"score":{"name":"nbt_first","objective":"inp_res"},"color":"white"},{"text":" last=","color":"gray"},{"score":{"name":"nbt_last","objective":"inp_res"},"color":"white"},{"text":" text=","color":"gray"},{"storage":"std:vm","nbt":"input.text","interpret":true,"color":"green"}]
