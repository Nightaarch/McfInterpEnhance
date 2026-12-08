execute store result score @s demo_slots if slots entity @s inventory.* minecraft:diamond
tellraw @a ["",{"text":"[Slots] Diamonds: ","color":"green"},{"score":{"name":"@s","objective":"demo_slots"},"color":"aqua"}]
