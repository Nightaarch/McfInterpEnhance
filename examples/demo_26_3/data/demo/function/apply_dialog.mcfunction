$data modify storage demo:dialog_cfg title set value "$(title)"
$data modify storage demo:dialog_cfg block set value "$(block)"
$data modify storage demo:dialog_cfg lit set value "$(lit)"
$data modify storage demo:dialog_cfg height set value $(height)
$scoreboard players set #dialog_height demo_score $(height)
$setblock 20 65 4 $(block)
$tellraw @a ["",{"text":"[Dialog Applied] ","color":"gold"},{"text":"$(title) -> $(block) h=$(height)","color":"aqua"}]
