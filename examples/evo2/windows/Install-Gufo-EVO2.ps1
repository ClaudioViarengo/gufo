# Windows PowerShell 5.1 / PowerShell 7. No elevation required.
[CmdletBinding()]
param(
    [string]$Destination = (Join-Path $env:LOCALAPPDATA 'Gufo-EVO2-0.44.0'),
    [string]$Cache = (Join-Path $env:LOCALAPPDATA 'Gufo-EVO2-Downloads'),
    [ValidateSet('auto','1','2')][string]$OpenCodeSchema='auto',
    [ValidateRange(1024,65535)][int]$GuiPort=8090,
    [ValidateRange(1024,65535)][int]$EnginePort=8080,
    [ValidateSet('Standard','Uncensored','Both')][string]$DownloadModels,
    [string]$ModelPath, [string]$ModelsDir, [switch]$SkipModels,
    [switch]$UpdateModels, [switch]$SkipOpenCode, [switch]$NoShortcut
)
$ErrorActionPreference='Stop'
if($DownloadModels -and ($ModelPath -or $SkipModels)){throw 'Use -DownloadModels separately from -ModelPath or -SkipModels.'}
if (![Environment]::Is64BitProcess -or $env:OS -ne 'Windows_NT') {throw 'Use 64-bit PowerShell on Windows.'}
if($GuiPort -eq $EnginePort){throw 'GUI and engine ports must differ.'}
$Destination=[IO.Path]::GetFullPath($Destination)
$Cache=[IO.Path]::GetFullPath($Cache)
if($UpdateModels){
    foreach($part in 'launcher.py','python\python.exe','options.json','runtime\gufo.exe'){
        if(!(Test-Path -LiteralPath (Join-Path $Destination $part) -PathType Leaf)){throw 'Select a previous EVO 2 ZIP installation using -Destination.'}
    }
    if((Get-FileHash -LiteralPath "$Destination\runtime\gufo.exe").Hash -ne (Get-FileHash -LiteralPath "$PSScriptRoot\gufo-evo2.exe").Hash){throw 'Different engine version. Use a new destination.'}
}elseif(Test-Path -LiteralPath $Destination){throw "Installation already exists. Choose a new -Destination or use the existing launcher: $Destination"}
if($Cache.StartsWith($Destination+'\',[StringComparison]::OrdinalIgnoreCase) -or $Cache -eq $Destination){throw 'Use an external cache folder.'}
$engine=Join-Path $PSScriptRoot 'gufo-evo2.exe'
if((Get-FileHash -LiteralPath $engine -Algorithm SHA256).Hash -ne 'af978c89bd4d3da95134d6d9169ba63946af1b706273808b7b533fe7f526916d'){throw 'Engine checksum mismatch.'}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$items=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'dependencies.json') -Raw | ConvertFrom-Json
if($UpdateModels){$items=@($items|Where-Object {$_.name -match '^(gguf|numpy|pyyaml)-'})}
[IO.Directory]::CreateDirectory($Cache) | Out-Null
function Test-GufoDependency($Path,$Item){
    return (Test-Path -LiteralPath $Path -PathType Leaf) -and (Get-Item -LiteralPath $Path).Length -eq $Item.size -and (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -eq $Item.hash
}
foreach($item in $items){
    if($item.name -notmatch '^[a-zA-Z0-9._-]+$' -or $item.url -notmatch '^https://(github\.com|www\.python\.org|files\.pythonhosted\.org)/'){throw 'Invalid download manifest'}
    $file=Join-Path $Cache $item.name
    if(!(Test-GufoDependency $file $item)){
        if(Test-Path -LiteralPath $file){throw "Cached file does not match the manifest. Check $file or choose a new -Cache."}
        Write-Host "Downloading $($item.name)"
        $tmp="$file.$([guid]::NewGuid()).part"
        & "$env:SystemRoot\System32\curl.exe" -fLsS --retry 3 --proto '=https' --proto-redir '=https' -o $tmp $item.url
        if($LASTEXITCODE -ne 0 -or !(Test-GufoDependency $tmp $item)){throw "Failed download or checksum: $($item.name)"}
        [IO.File]::Move($tmp,$file)
    }
}
$python=Join-Path $Destination 'python\python.exe'
$work=$Destination+'.install-'+[guid]::NewGuid().ToString('N')
[IO.Directory]::CreateDirectory($work)|Out-Null
if($UpdateModels){
    $tools="$Destination\model-tools-evo2.2"
    if(!(Test-Path -LiteralPath $tools)){
        foreach($item in $items){
            [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $Cache $item.name),$work)
        }
        [IO.Directory]::Move($work,$tools)
    }else{[IO.Directory]::Delete($work)}
    foreach($name in 'Models.cmd','prepare_models.py','huggingface.json','multilingual.py','QwenConverter.cs','Convert-Qwen.ps1','README.txt'){
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $Destination -Force
    }
    Write-Host "Model tools updated in $Destination"
}else{
foreach($name in 'gui','launcher.py','Models.cmd','prepare_models.py','huggingface.json','multilingual.py','QwenConverter.cs','Convert-Qwen.ps1','LICENSE','licenses','NOTICE','THIRD_PARTY_NOTICES.md','README.txt','dependencies.json'){
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $work -Recurse
}
Write-Host 'Extracting verified dependencies...'
foreach($item in $items){
    $folder=switch($item.kind){'wheel' {'python\packages'} 'python' {'python'} 'runtime' {'runtime'} default {throw 'Unknown dependency'}}
    [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $Cache $item.name),(Join-Path $work $folder))
}
[IO.File]::WriteAllLines("$work\python\python312._pth",[string[]]@('python312.zip','.','packages'),[Text.Encoding]::ASCII)
Rename-Item -LiteralPath "$work\runtime\gufo.exe" -NewName 'gufo-upstream.exe'
Copy-Item -LiteralPath $engine -Destination "$work\runtime\gufo.exe"
& "$work\runtime\gufo.exe" --version
if($LASTEXITCODE){throw 'Engine check failed. Check AMD graphics driver and VC++ x64 runtime.'}
[IO.Directory]::CreateDirectory("$work\models")|Out-Null
@{guiPort=$GuiPort;enginePort=$EnginePort;schema=$OpenCodeSchema;opencode=(!$SkipOpenCode)}|ConvertTo-Json|Set-Content -LiteralPath "$work\options.json" -Encoding ASCII
[IO.Directory]::Move($work,$Destination)

& $python -X utf8 "$Destination\launcher.py" --install
if($LASTEXITCODE){throw "Launcher configuration failed. See README.txt in $Destination for recovery."}
if(!$NoShortcut){
    $desktop=[Environment]::GetFolderPath('DesktopDirectory')
    $shortcut=Join-Path $desktop 'Gufo EVO 2.lnk'
    if(!(Test-Path -LiteralPath $shortcut)){
        $link=(New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
        $link.TargetPath="$Destination\python\pythonw.exe"
        $link.Arguments='-X utf8 "'+$Destination+'\launcher.py"'
        $link.WorkingDirectory=$Destination
        $link.Save()
    }else{Write-Warning 'Existing shortcut left unchanged.'}
}
Write-Host "Installed in $Destination"
}
if(!$SkipModels){
    $params=@()
    if($DownloadModels){$params+=@('--download',$DownloadModels)}
    if($ModelPath){$params+=@('--model',$ModelPath)}
    if($ModelsDir){$params+=@('--directory',$ModelsDir)}
    & $python -X utf8 "$Destination\prepare_models.py" @params
    if($LASTEXITCODE){throw "Gufo installed. Retry model preparation with $Destination\Models.cmd."}
}
Write-Host 'Open Gufo EVO 2 from the desktop. Restart OpenCode after saving presets.'
