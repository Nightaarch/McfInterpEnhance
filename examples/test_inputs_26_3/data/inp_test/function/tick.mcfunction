# Poll active #3 Keyboard or #4 Dialog input each tick
execute if score input_open vm_regs matches 1 run function inp_test:poll_keyboard
execute if score input_open vm_regs matches 2 run function inp_test:poll_dialog
