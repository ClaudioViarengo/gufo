param([ValidateRange(1,24)][int]$Jobs=8)
$ErrorActionPreference='Stop'
. "$PSScriptRoot/../env.ps1"
$env:CARGO_BUILD_JOBS=[string][Math]::Min(6,$Jobs)
[System.Diagnostics.Process]::GetCurrentProcess().PriorityClass='BelowNormal'
python -B "$PSScriptRoot/tools/prepare_ffmpeg.py"
if($LASTEXITCODE){exit $LASTEXITCODE}
Set-Location "$PSScriptRoot/source"
$prefix="$s/vcpkg/installed/evo".Replace('\','/')
$env:PKG_CONFIG_PATH="$PSScriptRoot/cache/ffmpeg-dev/lib/pkgconfig;$prefix/lib/pkgconfig;$prefix/share/pkgconfig"
$env:PATH="$prefix/tools/pkgconf;$prefix/bin;$env:PATH"
$xrt="$s/xrt/xrt_sdk/xrt/share/cmake/XRT".Replace('\','/')
cmake --preset windows-release -B build/x3 -DVCPKG_MANIFEST_INSTALL=OFF -DVCPKG_MANIFEST_MODE=OFF -DVCPKG_TARGET_TRIPLET=evo -DVCPKG_HOST_TRIPLET=evo "-DVCPKG_INSTALLED_DIR=$s/vcpkg/installed" "-DVCPKG_OVERLAY_TRIPLETS=$s/triplets" "-DCMAKE_PREFIX_PATH=$prefix" "-DXRT_DIR=$xrt" "-DGUFO_RELEASE_VERSION=0.44.0-evo3-hybrid" "-DGUFO_REVISION=v0.44.0-evo3-hybrid-local" "-DGUFO_EXTENSIONS=qwen;qwen4_35b_a3b;inkling2;embedding_gemma2" -DCMAKE_HIP_ARCHITECTURES=gfx1151 "-DPython3_EXECUTABLE=$(python -c 'import sys;print(sys.executable)')" *> "$PSScriptRoot/config-x3.log"
if($LASTEXITCODE){Get-Content "$PSScriptRoot/config-x3.log" -Tail 26;exit 1}
cmake --build build/x3 --target gufo --parallel $Jobs *> "$PSScriptRoot/build-x3.log"
$code=$LASTEXITCODE; Get-Content "$PSScriptRoot/build-x3.log" -Tail 5; if($code){exit $code}





$bin = Join-Path $PSScriptRoot 'bin'
New-Item -ItemType Directory -Path $bin -Force | Out-Null
Copy-Item -LiteralPath 'build/x3/gufo.exe' -Destination "$bin/gufo-x3.exe"
Copy-Item -LiteralPath 'build/x3/gufo-video-libraries.txt' -Destination $bin
foreach($file in Get-Content 'build/x3/gufo-video-libraries.txt'){
    Copy-Item -LiteralPath "$PSScriptRoot/cache/ffmpeg-dev/bin/$file" -Destination $bin
}
Write-Output 'Build X3 completata. Nessun modello avviato.'
