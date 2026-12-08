# Handle submitted #4 Dialog text: record length, first/last ASCII, and echo
function std:input/consume_ready
function std:input/length
scoreboard players operation dlg_len inp_res = rax vm_regs
scoreboard players set dlg_first inp_res 0
scoreboard players set dlg_last inp_res 0
scoreboard players set r0 vm_regs 0
function std:input/char_at
scoreboard players operation dlg_first inp_res = rax vm_regs
scoreboard players operation r0 vm_regs = dlg_len inp_res
scoreboard players remove r0 vm_regs 1
function std:input/char_at
scoreboard players operation dlg_last inp_res = rax vm_regs
scoreboard players set dlg_ready inp_res 1
tellraw @a ["",{"text":"[DLG OK] len=","color":"light_purple"},{"score":{"name":"dlg_len","objective":"inp_res"},"color":"yellow"},{"text":" first=","color":"gray"},{"score":{"name":"dlg_first","objective":"inp_res"},"color":"white"},{"text":" last=","color":"gray"},{"score":{"name":"dlg_last","objective":"inp_res"},"color":"white"},{"text":" text=","color":"gray"},{"storage":"std:vm","nbt":"input.text","interpret":true,"color":"white"}]
