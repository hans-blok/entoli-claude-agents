<#
.SYNOPSIS
  Pingt doorlopend een adres en logt elke meting naar een CSV-bestand.
  Haperingen (time-out of responstijd boven de drempel) worden gemarkeerd
  en in rood op het scherm getoond. Stoppen met Ctrl+C; dan volgt een samenvatting.

.VOORBEELDEN
  .\ping-logger.ps1                          # pingt de router (standaardgateway)
  .\ping-logger.ps1 -Doel 1.1.1.1            # pingt een adres op internet
  .\ping-logger.ps1 -DrempelMs 30 -IntervalMs 500

  Werkt in Windows PowerShell 5.1 en PowerShell 7.
#>
param(
    [string]$Doel       = '',
    [int]   $IntervalMs = 1000,   # tijd tussen pings
    [int]   $TimeoutMs  = 1000,   # na deze tijd telt een ping als verloren
    [int]   $DrempelMs  = 50,     # responstijd hierboven telt als hapering
    [string]$LogPad     = ''
)

if (-not $Doel) {
    $Doel = (Get-NetRoute -DestinationPrefix 0.0.0.0/0 |
             Sort-Object RouteMetric | Select-Object -First 1).NextHop
}
if (-not $LogPad) {
    $map    = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
    $LogPad = Join-Path $map ("ping-log_{0}_{1}.csv" -f ($Doel -replace '[^\w\.-]', '_'), (Get-Date -Format 'yyyyMMdd_HHmm'))
}

# Puntkomma als scheidingsteken, zodat Nederlandse Excel het direct goed opent
if (-not (Test-Path $LogPad)) {
    Add-Content -Path $LogPad -Value 'Tijd;Doel;Status;Responstijd_ms;Hapering' -Encoding UTF8
}

$ping    = New-Object System.Net.NetworkInformation.Ping
$timer   = [System.Diagnostics.Stopwatch]::new()
$totaal  = 0
$verlies = 0
$haper   = 0
$tijden  = New-Object System.Collections.Generic.List[int]
$start   = Get-Date

Write-Host "Pingen naar $Doel elke $IntervalMs ms, drempel $DrempelMs ms."
Write-Host "Log: $LogPad"
Write-Host "Stoppen met Ctrl+C."

try {
    while ($true) {
        $timer.Restart()
        $tijd = Get-Date -Format 'yyyy-MM-dd HH:mm:ss.fff'
        $rt   = $null
        try {
            $antw   = $ping.Send($Doel, $TimeoutMs)
            $status = $antw.Status.ToString()
            if ($antw.Status -eq [System.Net.NetworkInformation.IPStatus]::Success) {
                $rt = [int]$antw.RoundtripTime
            }
        }
        catch {
            $status = 'Fout'
        }

        $totaal++
        if ($null -eq $rt) { $verlies++ } else { $tijden.Add($rt) }

        $isHaper = ($null -eq $rt) -or ($rt -gt $DrempelMs)
        if ($isHaper) { $haper++ }

        Add-Content -Path $LogPad -Encoding UTF8 -Value ("{0};{1};{2};{3};{4}" -f `
            $tijd, $Doel, $status, $(if ($null -eq $rt) { '' } else { $rt }), $(if ($isHaper) { 'JA' } else { '' }))

        if ($isHaper) {
            $tekst = if ($null -eq $rt) { $status } else { "$rt ms" }
            Write-Host "$tijd  HAPERING  $tekst" -ForegroundColor Red
        }

        $rest = $IntervalMs - [int]$timer.ElapsedMilliseconds
        if ($rest -gt 0) { Start-Sleep -Milliseconds $rest }
    }
}
finally {
    Write-Host ''
    Write-Host ("Samenvatting {0:HH:mm:ss} tot {1:HH:mm:ss}" -f $start, (Get-Date))
    Write-Host ("Pings: {0}, verloren: {1} ({2:N1}%), haperingen: {3} ({4:N1}%)" -f `
        $totaal, $verlies, $(if ($totaal) { 100 * $verlies / $totaal } else { 0 }),
        $haper,  $(if ($totaal) { 100 * $haper / $totaal } else { 0 }))
    if ($tijden.Count -gt 0) {
        $m = $tijden | Measure-Object -Minimum -Average -Maximum
        $jitter = 0
        if ($tijden.Count -gt 1) {
            $som = 0
            for ($i = 1; $i -lt $tijden.Count; $i++) { $som += [math]::Abs($tijden[$i] - $tijden[$i - 1]) }
            $jitter = $som / ($tijden.Count - 1)
        }
        Write-Host ("Responstijd min/gem/max: {0} / {1:N1} / {2} ms, jitter: {3:N1} ms" -f `
            $m.Minimum, $m.Average, $m.Maximum, $jitter)
    }
    Write-Host "Log: $LogPad"
}
