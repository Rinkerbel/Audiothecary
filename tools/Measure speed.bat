@echo off
rem Measures how quick speech recognition is on this computer. Audiothecary is a free app that prepares audiobooks, and it
rem finds the chapters by listening. This helps it to say beforehand how long that takes on all kinds of computers.
rem It downloads up to 2 GB into a folder of its own, and removes that at the end. Nothing is installed, and nothing is sent.
rem The result is a small file next to this one. It only has the hardware and the speeds in it.
setlocal
title Speed test for Audiothecary
set "MEASURE_ME=%~f0"
set "MEASURE_HERE=%~dp0"
if /i "%PROCESSOR_ARCHITECTURE%"=="x86" if not defined PROCESSOR_ARCHITEW6432 goto old
powershell -NoProfile -Command "exit [int]($PSVersionTable.PSVersion.Major -lt 5)" >nul 2>nul || goto old
echo This measures how quick speech recognition is on this computer. It is for Audiothecary, a free app that prepares
echo audiobooks and finds their chapters by listening. It helps the app to say beforehand how long that takes.
echo.
echo It downloads up to 2 GB, takes 10 to 60 minutes, and removes the downloads at the end. Nothing is sent. The result
echo is a small file with the hardware and the speeds, without names or folders.
echo.
echo Please plug in the charger. You can stop with Ctrl+C and start this again, and it keeps what was downloaded.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:MEASURE_ME); $p = Join-Path $env:TEMP 'audiothecary-speed-test.ps1'; [IO.File]::WriteAllText($p, $t.Substring($t.IndexOf('# ----' + ' the measurement') )); try { & $p } catch { Write-Host ''; Write-Host ('It stopped: ' + $_.Exception.Message); Write-Host $_.InvocationInfo.PositionMessage } finally { Remove-Item $p }"
echo.
pause
exit /b
:old
echo This needs a 64-bit Windows 10 or newer, or Windows PowerShell 5.1. It does not work on this computer.
echo The speech recognition of Audiothecary needs a 64-bit Windows too.
pause
exit /b

# ---- the measurement
# Measures how quick speech recognition is on this computer. It writes one small file with the hardware and the speeds.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072 } catch {}
$here = $env:MEASURE_HERE
$work = Join-Path $env:LOCALAPPDATA 'audiothecary-speed-test'
$null = New-Item -ItemType Directory -Force $work
$clock = [Diagnostics.Stopwatch]::StartNew()
$limit = 30 * 60        # seconds, without the downloads
$paused = 0.0
$result = [ordered]@{ version = 1; steps = @(); notes = @() }

$done = 0; $planned = 0
$needs = @{ tiny = 185; base = 255; small = 525; parakeet = 700; turbo = 1250 }      # MB of memory

function Say($text) { Write-Host $text }
# Without the folders of this computer, which can have a name in them.
function Clean($text) { ("$text" -replace '[A-Za-z]:[\\/][^''"\r\n]*[\\/]', '').Trim() }
function Note($text) { $text = Clean $text; $script:result.notes += $text; Say "  $text" }
function Spent { $script:clock.Elapsed.TotalSeconds - $script:paused }
function Ask($what) { try { & $what } catch { $null } }

# ---- what this computer is

Say 'Looking at the hardware...'
$cpu = @(Ask { Get-CimInstance Win32_Processor })[0]
$logical = [Environment]::ProcessorCount
$cores = if ($cpu -and $cpu.NumberOfCores) { [int]$cpu.NumberOfCores } else { $logical }
$result.processor = [ordered]@{ name = "$($cpu.Name)".Trim(); cores = $cores; threads = $logical; mhz = $cpu.MaxClockSpeed; l2 = $cpu.L2CacheSize; l3 = $cpu.L3CacheSize }
$sticks = @(Ask { Get-CimInstance Win32_PhysicalMemory })
$result.memory = [ordered]@{ gb = [math]::Round((Ask { (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory }) / 1GB, 1); sticks = @($sticks | Where-Object { $_ }).Count; mhz = @($sticks | Where-Object { $_ } | ForEach-Object { $_.ConfiguredClockSpeed }) }
$result.windows = "$(Ask { (Get-CimInstance Win32_OperatingSystem).Version })"
$result.cards = @(Ask { Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name)" } })
# The memory of the cards, also where no program of the maker is there.
$result.card_memory = @(Ask { Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*' -ErrorAction SilentlyContinue |
    Where-Object { $_.'HardwareInformation.qwMemorySize' } | ForEach-Object { "$($_.DriverDesc): $([math]::Round($_.'HardwareInformation.qwMemorySize' / 1MB)) MB" } })
$result.winsat = Ask { $w = Get-CimInstance Win32_WinSAT; [ordered]@{ cpu = $w.CPUScore; memory = $w.MemoryScore; graphics = $w.GraphicsScore; d3d = $w.D3DScore } }
$battery = @(Ask { Get-CimInstance Win32_Battery } | Where-Object { $_ })
$result.battery = if ($battery.Count) { if ($battery[0].BatteryStatus -eq 1) { 'on battery' } else { 'plugged in' } } else { 'none' }
$plan = Ask { powercfg /getactivescheme | Select-Object -First 1 }
$result.power_plan = if ("$plan" -match '\(([^)]*)\)') { $Matches[1] } else { '' }
$code = @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class Facts {
    [DllImport("kernel32.dll")] public static extern bool IsProcessorFeaturePresent(uint one);
    [DllImport("nvcuda.dll")] static extern int cuInit(uint flags);
    [DllImport("nvcuda.dll")] static extern int cuDriverGetVersion(out int version);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetCount(out int count);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGet(out int device, int place);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetName(StringBuilder name, int size, int device);
    [DllImport("nvcuda.dll")] static extern int cuDeviceGetAttribute(out int value, int which, int device);
    public static string Nvidia() {
        int version, count, device;
        if (cuInit(0) != 0 || cuDriverGetVersion(out version) != 0 || cuDeviceGetCount(out count) != 0) return "no CUDA";
        string found = "driver " + version;
        for (int place = 0; place < count; place++) {
            StringBuilder name = new StringBuilder(200);
            cuDeviceGet(out device, place);
            cuDeviceGetName(name, 200, device);
            found += "; " + name;
            foreach (int which in new int[] { 13, 16, 36, 37, 75, 76 }) {   // clock, units, memory clock, memory width, generation
                int value;
                found += " " + which + "=" + (cuDeviceGetAttribute(out value, which, device) == 0 ? value : -1);
            }
        }
        return found;
    }
}
'@
$facts = $false
try { Add-Type -TypeDefinition $code; $facts = $true } catch { Note 'The details of the processor could not be read.' }
if ($facts) {
    $result.processor.avx2 = Ask { [Facts]::IsProcessorFeaturePresent(40) }
    $result.processor.avx512 = Ask { [Facts]::IsProcessorFeaturePresent(41) }
    $result.processor.avx = Ask { [Facts]::IsProcessorFeaturePresent(39) }
}
$nvidia = Test-Path "$env:SystemRoot\System32\nvcuda.dll"
if ($nvidia -and $facts) { $result.nvidia = Ask { [Facts]::Nvidia() } }
Say "  $($result.processor.name), $cores cores, $logical threads, $($result.memory.gb) GB of memory"
foreach ($card in $result.cards) { Say "  $card" }
if ($result.battery -eq 'on battery') {
    Say ''
    Say 'This laptop runs on its battery, and that makes it slower. Please plug it in.'
    $null = Read-Host 'Press Enter to go on'
    $again = @(Ask { Get-CimInstance Win32_Battery } | Where-Object { $_ })
    if ($again.Count -and $again[0].BatteryStatus -ne 1) { $result.battery = 'plugged in' }
}
$name = ("$($result.processor.name)" -replace '\(R\)|\(TM\)|CPU|Processor|with .*', '' -replace '@.*', '' -replace '[^A-Za-z0-9]+', '-').Trim('-')
if (-not $name) { $name = 'computer' }
$target = Join-Path $here "unfinished-$name.json"        # until everything is measured
function Save {
    $text = $script:result | ConvertTo-Json -Depth 8 -Compress
    try { [IO.File]::WriteAllText($script:target, $text) }
    catch {
        $script:target = Join-Path ([Environment]::GetFolderPath('Desktop')) (Split-Path -Leaf $script:target)
        [IO.File]::WriteAllText($script:target, $text)
    }
}
Save

# ---- downloads and programs

function Get-File($address, $name, $kind, $check, $mb) {
    $file = Join-Path $work $name
    if (Test-Path $file) { return $file }
    $began = $clock.Elapsed.TotalSeconds
    try {
        $request = [Net.WebRequest]::Create($address)
        $request.UserAgent = 'Mozilla/5.0'
        $answer = $request.GetResponse()
        $from = $answer.GetResponseStream()
        $to = [IO.File]::Create("$file.part")
        try {
            $block = New-Object byte[] 1048576
            $got = 0; $shown = -1.0
            while (($count = $from.Read($block, 0, $block.Length)) -gt 0) {
                $to.Write($block, 0, $count)
                $got += $count
                if ($clock.Elapsed.TotalSeconds - $shown -gt 0.5) {
                    $shown = $clock.Elapsed.TotalSeconds
                    Write-Host -NoNewline ("`r  Downloading {0}: {1} %, {2} of {3} MB " -f $name, [math]::Min(99, [math]::Floor($got / 1MB * 100 / $mb)), [math]::Floor($got / 1MB), $mb)
                }
            }
        } finally { $to.Close(); $from.Close(); $answer.Close() }
        Write-Host ("`r  Downloaded {0}, {1} MB{2}" -f $name, $mb, (' ' * 24))
        if ((Get-FileHash "$file.part" -Algorithm $kind).Hash -ne $check) { throw 'It is not the right file.' }
        Move-Item -Force "$file.part" $file
        return $file
    } catch {
        Say ''
        Note "$name could not be downloaded: $($_.Exception.GetBaseException().Message)"
        return $null
    } finally { $script:paused += $clock.Elapsed.TotalSeconds - $began }
}
function Get-Program($address, $name, $check, $mb, $exe = 'whisper-cli.exe') {
    $folder = Join-Path $work $name
    if (-not (Test-Path $folder)) {
        $zip = Get-File $address "$name.zip" 'SHA256' $check $mb
        if (-not $zip) { return $null }
        $began = $clock.Elapsed.TotalSeconds
        Expand-Archive $zip "$folder-new" -Force
        Move-Item "$folder-new" $folder
        Remove-Item $zip
        $script:paused += $clock.Elapsed.TotalSeconds - $began
    }
    $found = @(Get-ChildItem $folder -Recurse -Filter $exe)
    if ($found.Count) { $found[0].FullName } else { $null }
}
$models = [ordered]@{
    'tiny' = @('ggml-tiny.en-q5_1.bin', 'SHA1', '3fb92ec865cbbc769f08137f22470d6b66e071b6', 31, 0.7, 'tiny.en')
    'base' = @('ggml-base.en-q5_1.bin', 'SHA1', 'd26d7ce5a1b6e57bea5d0431b9c20ae49423c94a', 57, 1, 'base.en')
    'small' = @('ggml-small.en-q5_1.bin', 'SHA1', '20f54878d608f94e4a8ee3ae56016571d47cba34', 181, 3, 'small.en')
    'parakeet' = @('ggml-parakeet-tdt-0.6b-v3-q4_k.bin', 'SHA256', '8b205b8b39c6535e153de6fb11c51db46125d45c4f16ba496fe41a0fe71b885e', 396, 0.65, '')
    'turbo' = @('ggml-large-v3-turbo-q5_0.bin', 'SHA1', 'e050f7970618a659205450ad97eb95a18d69c9ee', 547, 10.7, 'large.v3.turbo')
}
function Get-Model($model) {
    $m = $models[$model]
    $from = if ($model -eq 'parakeet') { 'ggml-org/parakeet-GGUF' } else { 'ggerganov/whisper.cpp' }
    Get-File "https://huggingface.co/$from/resolve/main/$($m[0])" $m[0] $m[1] $m[2] $m[3]
}

# ---- the sound: the example that comes with whisper.cpp, cut in pieces

$jfk = Get-File 'https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.9.6/samples/jfk.wav' 'jfk.wav' 'SHA256' '59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e' 1
$program = Get-Program 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip' 'program-1.9.6' 'ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b' 9
if (-not $jfk -or -not $program) { throw 'The first files could not be downloaded. Is there an internet connection?' }
$bytes = [IO.File]::ReadAllBytes($jfk)
$speech = New-Object byte[] (11 * 32000 * 4)
for ($n = 0; $n -lt 4; $n++) { [Array]::Copy($bytes, $bytes.Length - 11 * 32000, $speech, $n * 11 * 32000, 11 * 32000) }
function Piece($file, $start, $seconds) {
    $size = [int]($seconds * 32000)
    $writer = New-Object IO.BinaryWriter ([IO.File]::Create($file))
    $ascii = [Text.Encoding]::ASCII
    $writer.Write($ascii.GetBytes('RIFF')); $writer.Write([int](36 + $size)); $writer.Write($ascii.GetBytes('WAVEfmt '))
    $writer.Write([int]16); $writer.Write([int16]1); $writer.Write([int16]1); $writer.Write([int]16000); $writer.Write([int]32000)
    $writer.Write([int16]2); $writer.Write([int16]16); $writer.Write($ascii.GetBytes('data')); $writer.Write($size)
    $writer.Write($speech, [int]($start * 16000) * 2, $size)
    $writer.Close()
}
for ($n = 0; $n -lt 12; $n++) {
    Piece (Join-Path $work "8-$n.wav") ($n * 0.5) 8.4
    Piece (Join-Path $work "28-$n.wav") ($n * 0.5) 28.4
}

# ---- one step

$null = Ask { Add-Type -AssemblyName Microsoft.VisualBasic }
$computer = Ask { New-Object Microsoft.VisualBasic.Devices.ComputerInfo }
function Free { if ($computer) { [math]::Round($computer.AvailablePhysicalMemory / 1MB) } else { 0 } }
function Pages-Out { $one = Ask { Get-CimInstance Win32_PerfRawData_PerfOS_Memory }; if ($one) { [double]$one.PagesOutputPersec } else { 0 } }
# The clock in MHz. Windows gives it as a part of the usual one.
function Clock-Now { $one = Ask { Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'" }; if ($one) { [math]::Round($one.PercentProcessorPerformance * $one.ProcessorFrequency / 100) } else { 0 } }
# Memory that is used and in all, clock, temperature and power.
$smi = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
function Card-Now { if ($nvidia -and (Test-Path $smi)) { "$(Ask { & $smi '--query-gpu=memory.used,memory.total,clocks.sm,temperature.gpu,power.draw' '--format=csv,noheader,nounits' })" } else { '' } }

function Run($exe, $given, $wait, $variables, $text) {
    $start = New-Object Diagnostics.ProcessStartInfo
    $start.FileName = $exe
    $start.Arguments = $given
    $start.WorkingDirectory = Split-Path $exe
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($key in $variables.Keys) { $start.EnvironmentVariables[$key] = $variables[$key] }
    $free = Free; $least = $free; $most = 0; $clocks = @(); $card = ''; $looked = -3.0
    $swapped = Pages-Out
    $began = [Diagnostics.Stopwatch]::StartNew()
    $process = [Diagnostics.Process]::Start($start)
    $null = Ask { $process.PriorityClass = 'BelowNormal' }       # as in the app
    $out = $process.StandardOutput.ReadToEndAsync()
    $err = $process.StandardError.ReadToEndAsync()
    try {
        while (-not $process.WaitForExit(200) -and $began.Elapsed.TotalSeconds -lt $wait) {
            $null = Ask { $process.Refresh(); $script:peak = $process.PeakWorkingSet64 / 1MB }
            $most = [math]::Max($most, [math]::Round($peak))
            $least = [math]::Min($least, (Free))
            Write-Host -NoNewline ("`r{0} {1:0} s" -f $text, $began.Elapsed.TotalSeconds)
            if ($began.Elapsed.TotalSeconds - $looked -gt 2) {
                $looked = $began.Elapsed.TotalSeconds
                $clocks += Clock-Now
                $now = Card-Now
                if ([double]('0' + ($now -split ',')[0]) -gt [double]('0' + ($card -split ',')[0])) { $card = $now }
            }
        }
        $ended = $process.HasExited
    } finally { if (-not $process.HasExited) { $null = Ask { $process.Kill(); $process.WaitForExit(20000) } } }
    $took = ($process.ExitTime - $process.StartTime).TotalSeconds
    $third = [math]::Max(1, [math]::Floor($clocks.Count / 3))
    @{
        seconds = [math]::Round($took, 2); code = $process.ExitCode; ended = $ended; said = "$($err.Result)`n$($out.Result)"
        watch = [ordered]@{
            free_before = $free; free_least = $least; used_most = $most; swapped_out = [math]::Round(((Pages-Out) - $swapped) * 4 / 1024)
            mhz_first = [math]::Round(($clocks | Select-Object -First $third | Measure-Object -Average).Average)
            mhz_last = [math]::Round(($clocks | Select-Object -Last $third | Measure-Object -Average).Average); card = $card
        }
    }
}
$peak = 0
# Lines that say what does the work, and what it took.
function Facts-In($said) {
    $found = [ordered]@{}
    foreach ($line in $said -split "`r?`n") {
        if ($line -notmatch 'time =|system_info|ggml_vulkan: \d|ggml_cuda|using \w+ backend|using device|Device \d|CUDA|backend from|ASSERT|error|failed') { continue }
        $line = Clean $line
        # Parakeet says its times after every piece, and only the last ones are for all of them.
        $key = if ($line -match '^(.*?time) =') { $Matches[1] -replace '\s+', ' ' } else { $line }
        $found[$key] = $line
    }
    @($found.Values | Select-Object -First 40)
}
function Spoken($name) {
    switch -Wildcard ($name) {
        'processor' { 'the processor' }
        'vulkan all' { 'the graphics card'; break }
        'vulkan *' { "graphics card $($name.Substring(7)) with Vulkan" }
        'cuda' { 'the NVIDIA card with CUDA' }
        default { $name.Substring(0, 1).ToUpper() + $name.Substring(1) }
    }
}
function Leave-Out($model, $where, $steps, $why) {
    $script:planned -= $steps
    Note "$(Spoken $model) was left out on $(Spoken $where), because $why."
}
function Does-Not-Fit($model) {
    $free = Free
    if ($free -and $free -lt $needs[$model]) { "it needs about $($needs[$model]) MB of memory and only $free MB are free" } else { '' }
}
function Step($exe, $where, $model, $threads, $length, $places, $wait, $variables = @{}) {
    $m = $models[$model]
    if ($model -eq 'parakeet') {
        $exe = Join-Path (Split-Path $exe) 'parakeet-cli.exe'
        if (-not (Test-Path $exe)) { Note "There is no program for parakeet on $where."; return $null }
    }
    $file = Join-Path $work $m[0]
    $given = "-m `"$file`" -otxt -t $threads"
    if ($model -eq 'parakeet') { $given += ' -ps' }
    else {
        $given += ' -l en'
        if ($where -eq 'processor' -and $length -eq 8) { $given += ' -ac 768' }
    }
    if ($where -eq 'processor') { $given += ' -ng' }
    for ($n = 0; $n -lt $places; $n++) {
        $given += " -f `"$work\$length-$n.wav`""
        if ($model -ne 'parakeet') { $given += " -of `"$work\$length-$n`"" }
    }
    if ($model -ne 'parakeet') { $given += " -ojf -dtw $($m[5]) -nfa" }
    $script:done++
    $text = '  [{0} of about {1}] {2} on {3}, {4} thread{5}, {6} x {7} s:' -f $done, [math]::Max($done, $planned), (Spoken $model), (Spoken $where), $threads, $(if ($threads -ne 1) { 's' }), $places, $length
    $got = Run $exe $given $wait $variables $text
    $worked = $got.ended -and $got.code -eq 0
    $memory = if (-not $worked -and $got.said -match '(?i)out ?of ?(device|host)? ?memory|failed to allocate|bad_alloc|unable to allocate|not enough memory') { 'ran out of memory' }
        elseif ($got.watch.swapped_out -gt 50 -and $got.watch.free_least -lt 500) { 'short of memory' } else { '' }
    $step = [ordered]@{ where = $where; model = $model; threads = $threads; length = $length; places = $places; seconds = $got.seconds; code = ('0x{0:X8}' -f $got.code); ended = $got.ended; memory = $memory; watch = $got.watch; facts = @(Facts-In $got.said) }
    $script:result.steps += $step
    Save
    $said = if ($worked) { '{0:0.0} s' -f $got.seconds } elseif ($got.ended) { "failed ($($step.code))" } else { 'too slow, stopped' }
    Write-Host ("`r{0} {1}{2}   " -f $text, $said, $(if ($memory) { ", $memory" }))
    if ($got.code -eq -1073741515) { Say '  It needs the Microsoft Visual C++ Redistributable: https://aka.ms/vs/17/release/vc_redist.x64.exe'; Say '  Please install that and start this file again.' }
    if ($worked) { $got.seconds } else { $null }
}

# ---- the processor

$small = [math]::Min([math]::Max(1, $logical - 1), [math]::Max(8, [math]::Floor($logical / 2)))      # as in the app
$large = [math]::Max(1, $logical - 1)
$several = @(1, 2, 4, 6, 8, $cores, 16, $large, $logical | Where-Object { $_ -le $logical } | Sort-Object -Unique)
$planned = 4 + 3 * (3 + $several.Count) + 1 + 13 + $(if ($nvidia) { 12 } else { 0 })
$each = 0.0         # seconds for the work 1, as far as it is known
Say ''
Say 'Measuring the processor. Please do not use the computer meanwhile.'
Say '  12 x 8 s means that it listens to 12 pieces of 8 seconds.'
$models.Keys | ForEach-Object { $_ } | ForEach-Object {
    $model = $_
    $effort = $models[$model][4]
    $guess = $each * $effort        # seconds for one place
    $steps = if ($model -in 'tiny', 'base') { 2 } else { 3 + $several.Count }
    $why = Does-Not-Fit $model
    if ($guess * 3 -gt 240 -or (Spent) -gt $limit) { $why = 'it would take too long' }
    if (-not $why -and -not (Get-Model $model)) { $why = 'it could not be downloaded' }
    if ($why) { Leave-Out $model 'processor' $steps $why; return }
    $places = if (-not $guess) { 12 } else { [math]::Max(3, [math]::Min(12, [math]::Floor(60 / $guess))) }
    $threads = if ($effort -ge 5) { $large } else { $small }
    $one = Step $program 'processor' $model $threads 8 1 400
    if ($null -eq $one) { return }
    $all = Step $program 'processor' $model $threads 8 $places 900
    if ($null -eq $all) { return }
    $pace = [math]::Max(0.01, ($all - $one) / ($places - 1))
    if ($model -ne 'parakeet') { $script:each = [math]::Max($each, $pace / $effort) }
    if ($model -in 'small', 'parakeet', 'turbo') {
        if ($pace * 8 -lt 200) { $null = Step $program 'processor' $model $threads 28 2 400 }
        $some = [math]::Max(2, [math]::Min(6, [math]::Floor(30 / $pace)))
        foreach ($count in $several) {
            if ($count -eq 1 -and $pace * $threads -gt 60) { continue }
            if ((Spent) -gt $limit) { break }
            $null = Step $program 'processor' $model $count 8 $some 300
        }
    }
}
# The same as at the start, to see whether the computer gets slower when it is warm.
if ($each -and $each * 3 * 12 -lt 200) { $null = Step $program 'processor' 'small' $small 8 12 400 }
$bench = Join-Path (Split-Path $program) 'whisper-bench.exe'
if (Test-Path $bench) {
    $got = Run $bench "-w 2 -t $cores" 90 @{} '  A short calculation without a model:'
    Say ''
    $result.calculation = [ordered]@{ threads = $cores; seconds = $got.seconds; ended = $got.ended; code = ('0x{0:X8}' -f $got.code); lines = @($got.said -split "`r?`n" | Where-Object { $_ -match 'GFLOPS' } | ForEach-Object { $_.Trim() }) }
    Save
}

# ---- the graphics cards

function Card-Steps($exe, $where, $variables) {
    Say '  The first start prepares the card.'
    $null = Step $exe $where 'base' 4 8 1 180 $variables       # the first start prepares the card, which takes longer
    $quick = $true
    foreach ($model in 'base', 'small', 'parakeet', 'turbo') {
        $why = Does-Not-Fit $model
        if (-not $quick -or (Spent) -gt 1.5 * $limit) { $why = 'it would take too long' }
        if (-not $why -and -not (Get-Model $model)) { $why = 'it could not be downloaded' }
        if ($why) { Leave-Out $model $where $(if ($model -eq 'base') { 2 } else { 3 }) $why; continue }
        $one = Step $exe $where $model 4 8 1 180 $variables
        if ($null -eq $one) { continue }
        $all = Step $exe $where $model 4 8 12 400 $variables
        $quick = $null -ne $all -and $all -lt 200
        if ($quick -and $model -ne 'base') { $null = Step $exe $where $model 4 28 4 300 $variables }
    }
}
if (Test-Path "$env:SystemRoot\System32\vulkan-1.dll") {
    Say ''
    Say 'Measuring the graphics card with Vulkan.'
    $vulkan = Join-Path $work 'program-vulkan-1.9.6'
    if (-not (Test-Path (Join-Path $vulkan 'ready'))) {
        $zip = Get-File 'https://github.com/ggml-org/llama.cpp/releases/download/b12359/llama-b12359-bin-win-vulkan-x64.zip' 'vulkan-1.9.6.zip' 'SHA256' 'e8d18c6e4210cca87e7307c2ea78363ac8d158e4e1397358ec96ab70b53a0d5e' 36
        if ($zip) {
            Copy-Item (Split-Path $program) $vulkan -Recurse -Force
            Expand-Archive $zip (Join-Path $work 'vulkan-new') -Force
            Copy-Item (Get-ChildItem (Join-Path $work 'vulkan-new') -Recurse -Filter 'ggml-vulkan.dll')[0].FullName $vulkan
            Remove-Item (Join-Path $work 'vulkan-new') -Recurse; Remove-Item $zip
            $null = New-Item -ItemType File (Join-Path $vulkan 'ready')
        }
    }
    $exe = Join-Path $vulkan 'whisper-cli.exe'
    if ((Test-Path $exe) -and (Get-Model 'base')) {
        $null = Step $exe 'vulkan all' 'base' 4 8 1 180
        $count = 0
        foreach ($line in $result.steps[-1].facts) { if ($line -match 'ggml_vulkan: (\d+) = ') { $count = [math]::Max($count, 1 + [int]$Matches[1]) } }
        if (-not $count) { Note 'No graphics card that works with Vulkan was found.' }
        $planned = $done + 12 * $count + $(if ($nvidia) { 12 } else { 0 })
        for ($place = 0; $place -lt $count; $place++) { Card-Steps $exe "vulkan $place" @{ GGML_VK_VISIBLE_DEVICES = "$place" } }
    }
} else { $planned -= 13; Note 'There is no Vulkan here.' }
if ($nvidia) {
    Say ''
    Say 'Measuring the NVIDIA card with CUDA.'
    $cuda = Get-Program 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-win-cuda-12.4.0-x64.zip' 'program-gpu' '34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039' 702
    # Not every copy of it has the program for Parakeet. It is the same as in the one for the processor.
    if ($cuda -and -not (Test-Path (Join-Path (Split-Path $cuda) 'parakeet-cli.exe'))) {
        $other = Get-Program 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip' 'program-parakeet' 'ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b' 9 'parakeet-cli.exe'
        if ($other) { foreach ($file in 'parakeet.dll', 'parakeet-cli.exe') { Copy-Item (Join-Path (Split-Path $other) $file) (Split-Path $cuda) } }
    }
    if ($cuda -and (Get-Model 'base')) { Card-Steps $cuda 'cuda' @{} }
}
$result.minutes = [math]::Round($clock.Elapsed.TotalMinutes, 1)
$result.complete = $true
Save
# The last part keeps two results of the same processor apart.
$final = Join-Path (Split-Path $target) ('speed-{0}-{1:x4}.json' -f $name, (Get-Random -Maximum 65536))
Move-Item $target $final
$target = $final
try { Remove-Item $work -Recurse -Force } catch { Say "You can delete the folder $work." }
Say ''
Say 'Done. Please send this file back:'
Say "  $target"
