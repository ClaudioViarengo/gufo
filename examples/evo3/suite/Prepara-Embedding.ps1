# Operazione manuale su disco. Non avvia il modello.
[CmdletBinding()]
param([switch]$Scarica)
$ErrorActionPreference='Stop'
$manifest=Get-Content -Raw -LiteralPath "$PSScriptRoot\source\src\models\embedding_gemma2\models.lock.json" | ConvertFrom-Json
$weights=$manifest.models.'embeddinggemma-2'.weights
if ($weights.source.hf -ne 'google/embeddinggemma-2' -or $weights.source.revision -notmatch '^[0-9a-f]{40}$') {throw 'Sorgente non riconosciuta.'}
if (!$Scarica) {
    Write-Output 'Download disattivato. Per procedere esplicitamente usa -Scarica con accesso al modello.'
    return
}
$directory=Join-Path $PSScriptRoot 'embeddinggemma-2'
New-Item -ItemType Directory -Path $directory -Force|Out-Null
$headers=@{}
if ($env:HF_TOKEN) {$headers.Authorization="Bearer $env:HF_TOKEN"}
foreach ($file in $weights.files) {
    if ($file.path -notmatch '^[A-Za-z0-9._/-]+$' -or $file.path -match '\.\.|^/' -or $file.sha256 -notmatch '^[0-9a-f]{64}$') {throw 'Manifest non valido.'}
    $dest=Join-Path $directory $file.path
    New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
    if (Test-Path -LiteralPath $dest) {
        if ((Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash -ne $file.sha256) {throw "File locale differente. Conservato $dest"}
        continue
    }
    $uri="https://huggingface.co/google/embeddinggemma-2/resolve/$($weights.source.revision)/$($file.path)"
    $part=$dest+'.part'
    Invoke-WebRequest -Uri $uri -Headers $headers -OutFile $part
    if ((Get-Item -LiteralPath $part).Length -ne $file.size -or (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $file.sha256) {
        throw "File incompleto o diverso dal manifest. Controlla $part"
    }
    Move-Item -LiteralPath $part -Destination $dest
}
Write-Output 'Checkpoint salvato e verificato. Nessun caricamento in memoria.'
