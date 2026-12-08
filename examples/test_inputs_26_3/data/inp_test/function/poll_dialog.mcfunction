# Tick helper for #4 Dialog polling
function std:input/dialog_poll
execute if score rax vm_regs matches 1 run function inp_test:on_dlg_done
