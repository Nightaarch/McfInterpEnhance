# Mode #5: Sample real-time player keys, slot, yaw100, and pitch100
function std:input/player_keys
scoreboard players operation ply_keys inp_res = rax vm_regs
function std:input/player_slot
scoreboard players operation ply_slot inp_res = rax vm_regs
function std:input/player_yaw100
scoreboard players operation ply_yaw inp_res = rax vm_regs
function std:input/player_pitch100
scoreboard players operation ply_pitch inp_res = rax vm_regs
tellraw @a ["",{"text":"[Player] keys=","color":"blue"},{"score":{"name":"ply_keys","objective":"inp_res"},"color":"white"},{"text":" slot=","color":"gray"},{"score":{"name":"ply_slot","objective":"inp_res"},"color":"white"},{"text":" yaw100=","color":"gray"},{"score":{"name":"ply_yaw","objective":"inp_res"},"color":"white"},{"text":" pitch100=","color":"gray"},{"score":{"name":"ply_pitch","objective":"inp_res"},"color":"white"}]
