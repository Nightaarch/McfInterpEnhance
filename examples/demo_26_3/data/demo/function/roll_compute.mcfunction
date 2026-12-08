execute store result score @s demo_score run compute default integer {type:"minecraft:uniform",min:10,max:99}
execute store result storage demo:stats roll int 1 run scoreboard players get @s demo_score
tellraw @a ["",{"text":"[Compute] Rolled: ","color":"aqua"},{"score":{"name":"@s","objective":"demo_score"},"color":"gold"}]
