# Puts "Start Clinic Demo" and "Stop Clinic Demo" on the desktop. Safe to repeat.
#   powershell -ExecutionPolicy Bypass -File make-shortcuts.ps1
$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath("Desktop")  # also right when OneDrive has moved it
$icons = "$env:SystemRoot\System32\imageres.dll"
$wanted = @(
    @{ Name = "Start Clinic Demo"; File = "start-demo.cmd"; Icon = 228 },
    @{ Name = "Stop Clinic Demo"; File = "stop-demo.cmd"; Icon = 229 }
)
foreach ($item in $wanted) {
    $shortcut = $shell.CreateShortcut((Join-Path $desktop "$($item.Name).lnk"))
    $shortcut.TargetPath = Join-Path $PSScriptRoot $item.File
    $shortcut.WorkingDirectory = $PSScriptRoot
    $shortcut.IconLocation = "$icons,$($item.Icon)"
    $shortcut.Description = $item.Name
    $shortcut.Save()
    "Made: $($item.Name)"
}
