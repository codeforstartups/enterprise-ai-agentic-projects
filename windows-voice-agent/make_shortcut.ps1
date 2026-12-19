# Creates the "Vani" desktop shortcut and starts Vani with Windows (Startup folder).
$root = $PSScriptRoot
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Startup'))) {
    $lnk = $ws.CreateShortcut((Join-Path $dir 'Vani.lnk'))
    $lnk.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
    $lnk.Arguments = '-m vani'
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = (Join-Path $root 'assets\vani.ico') + ',0'
    $lnk.Description = 'Vani - voice assistant for Windows'
    $lnk.Save()
    "Created $(Join-Path $dir 'Vani.lnk')"
}
