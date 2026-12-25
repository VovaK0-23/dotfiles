require("my.remap")

vim.opt.clipboard:append { 
	'unnamed', 
	'unnamedplus' 

}

vim.cmd [[set undodir=~/.config/nvim/undo]]
vim.cmd [[set undofile]]
vim.cmd [[set undolevels=1000]]
