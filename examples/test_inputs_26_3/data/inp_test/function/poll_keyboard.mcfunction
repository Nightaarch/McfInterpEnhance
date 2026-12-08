# Tick helper for #3 Keyboard polling
function std:input/keyboard_poll
execute if score rax vm_regs matches 1 run function inp_test:on_kb_done
