scoreboard objectives add demo_score dummy
scoreboard objectives add demo_tick dummy
scoreboard objectives add demo_slots dummy
scoreboard objectives add demo_trigger trigger
scoreboard players set @s demo_score 0
scoreboard players set #ticks demo_tick 0
scoreboard players set #houses demo_score 0
scoreboard players set #shader_on demo_score 0
scoreboard players enable @s demo_trigger
data modify storage demo:cfg mode set value "mc_26_3"
give @s minecraft:diamond 3
function demo:menu
