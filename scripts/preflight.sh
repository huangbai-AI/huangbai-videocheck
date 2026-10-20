#!/bin/sh

set -u

has_command() {
  command -v "$1" >/dev/null 2>&1
}

show_command() {
  label="$1"
  shift

  for candidate in "$@"; do
    if has_command "$candidate"; then
      printf '✓ %-14s %s\n' "$label" "$(command -v "$candidate")"
      return 0
    fi
  done

  printf '– %-14s 未找到（可使用 Agent 原生能力或其他替代工具）\n' "$label"
  return 1
}

printf 'Videocheck 环境检查\n\n'

show_command '批注网站运行' python3 python || true
show_command '视频处理' ffmpeg || true
show_command '视频信息' ffprobe || true
show_command '语音识别' whisper-cli whisper faster-whisper || true
show_command '画面 OCR' paddleocr tesseract || true
show_command '飞书写入' lark-cli || true
show_command '网页下载' yt-dlp || true

printf '\n说明：缺少单个工具不等于无法使用。请让 Agent 按 SKILL.md 的优先级选择原生能力、连接器、开放接口或本地降级结果。\n'
