execute if score #shader_on demo_score matches 0 run return run function demo:_shader_on
posteffect clear @s
scoreboard players set #shader_on demo_score 0
tellraw @a {"text":"[PostEffect] Cleared shaders","color":"gray"}
