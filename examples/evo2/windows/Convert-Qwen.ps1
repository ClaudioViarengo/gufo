param([string]$Source,[string]$OutputPath,[ValidateSet('Standard','Uncensored','Vision')][string]$Variant)
$ErrorActionPreference='Stop'
Add-Type -Path "$PSScriptRoot\QwenConverter.cs"
if ($Variant -eq 'Standard') {
    [EvoQwenConverter44HC]::Run($Source,$OutputPath,$true)
} else {
    [EvoQwenConverter44HC]::Atomic($Source,$OutputPath,($Variant -eq 'Vision'))
}
