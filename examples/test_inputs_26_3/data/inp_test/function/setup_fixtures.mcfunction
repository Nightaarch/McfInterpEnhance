# Forceload chunk (0, 0) and place #2 NBT fixtures (Lectern + Oak Sign)
forceload add 0 0 0 0
setblock 2 65 0 minecraft:lectern[facing=north,has_book=true]{Book:{id:"minecraft:writable_book",count:1,components:{"minecraft:writable_book_content":{pages:[{raw:" !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~"}]}}}}
setblock 4 65 0 minecraft:oak_sign{front_text:{messages:["\"'\\!@#$%^&*()_+-=[]{}|;:,.<>?/~`","MC 26.3 Sign ASCII","",""]}}
