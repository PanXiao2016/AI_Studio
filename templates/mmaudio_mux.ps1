# mmaudio_mux.ps1
# 把 MMAudio 生成的音轨合流回视频，默认做：假立体声 + 响度归一 + 48kHz + 时长对齐。
#
# 用法：
#   .\mmaudio_mux.ps1 -Video "D:\AI创作\videos\2026-10\clip.mp4" -Audio "G:\...\mmaudio\fx_00003.flac"
#   .\mmaudio_mux.ps1 -Video ... -Audio ... -Out "D:\out.mp4"      # 指定输出
#   .\mmaudio_mux.ps1 -Video ... -Audio ... -Simple                # 只合流，不处理音轨
#
# 为什么要有这个脚本：
#   - MMAudio 输出是单声道 44.1kHz，直接合流听感窄、响度也不一定匹配
#   - loudnorm 会把采样率上采样到 192kHz，必须补 aresample=48000
#   - 音频 5.0155s / 视频 5.0625s 差 47ms，要靠 -shortest 裁齐
#   - filter_complex 里的 [a][b] 在 PowerShell 里是通配符语法，容易手打出错

param(
  [Parameter(Mandatory=$true)][string]$Video,
  [Parameter(Mandatory=$true)][string]$Audio,
  [string]$Out,
  [switch]$Simple
)

if(-not (Test-Path -LiteralPath $Video)){ Write-Error "视频不存在: $Video"; exit 1 }
if(-not (Test-Path -LiteralPath $Audio)){ Write-Error "音频不存在: $Audio"; exit 1 }

if(-not $Out){
  $dir  = Split-Path -LiteralPath $Video -Parent
  $base = [System.IO.Path]::GetFileNameWithoutExtension($Video)
  $Out  = Join-Path $dir "${base}_音效.mp4"
}

if($Simple){
  & ffmpeg -y -hide_banner -v error -i $Video -i $Audio `
    -c:v copy -c:a aac -b:a 192k -shortest $Out
} else {
  $fc = "[1:a]asplit[a][b];[b]adelay=12[a2];[a][a2]amerge=inputs=2,loudnorm=I=-18:TP=-2:LRA=7,aresample=48000[out]"
  & ffmpeg -y -hide_banner -v error -i $Video -i $Audio `
    -filter_complex $fc -map 0:v -map "[out]" `
    -c:v copy -c:a aac -b:a 192k -shortest $Out
}

if($LASTEXITCODE -ne 0){ Write-Error "ffmpeg 失败 (exit $LASTEXITCODE)"; exit 1 }

$probe = (& ffprobe -v error -select_streams a:0 -show_entries stream=channels,sample_rate -show_entries format=duration -of default=nw=1 $Out) -join ' '
$mb = [math]::Round((Get-Item -LiteralPath $Out).Length / 1MB, 2)
"OK -> $Out  (${mb} MB)"
"    $probe"
