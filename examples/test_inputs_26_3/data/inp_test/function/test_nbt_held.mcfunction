# Mode #2c/2d: Read held Book & Quill page 0 + held item custom_name
scoreboard players set r0 vm_regs 0
function std:input/read_book
scoreboard players operation book_len inp_res = rax vm_regs
tellraw @a ["",{"text":"[NBT Book] len=","color":"aqua"},{"score":{"name":"book_len","objective":"inp_res"},"color":"yellow"},{"text":" text=","color":"gray"},{"storage":"std:vm","nbt":"input.text","interpret":true,"color":"green"}]
function std:input/read_item_name
scoreboard players operation item_len inp_res = rax vm_regs
tellraw @a ["",{"text":"[NBT Item] len=","color":"aqua"},{"score":{"name":"item_len","objective":"inp_res"},"color":"yellow"},{"text":" name=","color":"gray"},{"storage":"std:vm","nbt":"input.text","interpret":true,"color":"green"}]
