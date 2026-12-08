# Handle submitted #3 Keyboard text: record length, first/last ASCII, and echo
function std:input/consume_ready
function std:input/length
scoreboard players operation kb_len inp_res = rax vm_regs
scoreboard players set kb_first inp_res 0
scoreboard players set kb_last inp_res 0
scoreboard players set r0 vm_regs 0
function std:input/char_at
scoreboard players operation kb_first inp_res = rax vm_regs
scoreboard players operation r0 vm_regs = kb_len inp_res
scoreboard players remove r0 vm_regs 1
function std:input/char_at
scoreboard players operation kb_last inp_res = rax vm_regs
scoreboard players set kb_ready inp_res 1
tellraw @a ["",{"text":"[KB OK] len=","color":"green"},{"score":{"name":"kb_len","objective":"inp_res"},"color":"yellow"},{"text":" first=","color":"gray"},{"score":{"name":"kb_first","objective":"inp_res"},"color":"white"},{"text":" last=","color":"gray"},{"score":{"name":"kb_last","objective":"inp_res"},"color":"white"},{"text":" text=","color":"gray"},{"storage":"std:vm","nbt":"input.text","interpret":true,"color":"white"}]
