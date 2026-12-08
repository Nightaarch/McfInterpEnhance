fill 11 64 1 18 64 7 minecraft:stone_bricks
fill 11 65 1 18 67 7 minecraft:poplar_planks hollow
fill 11 68 1 18 68 7 minecraft:red_wool_stairs
setblock 12 66 1 minecraft:glass
setblock 14 65 4 minecraft:lectern{Book:{id:"minecraft:writable_book",components:{"minecraft:writable_book_content":{pages:[{raw:"MC 26.3 House"}]}}}}
setblock 16 65 2 minecraft:redstone_lamp[lit=false]
setblock 17 65 5 minecraft:blue_cushion
setblock 17 65 6 minecraft:straw_bed
scoreboard players add #houses demo_score 1
data modify storage demo:world last_build set value "cabin_26_3"
tellraw @a {"text":"[Demo 26.3] Built 26.3 house across chunks (0,0) and (1,0) at Y=64..68!","color":"green"}
