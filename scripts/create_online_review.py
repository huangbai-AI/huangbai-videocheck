#!/usr/bin/env python3
"""Prepare a private, deployable review site from verified video storyboards."""
import argparse
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from create_review import ROOT, run_json, validate_rows

STATIC = ROOT / 'assets/review-app/static'
ONLINE = ROOT / 'assets/online-review'


def stamp(time):
    centiseconds = round(time * 100)
    return f'{centiseconds // 6000:02}:{centiseconds // 100 % 60:02}.{centiseconds % 100:02}'


def read_manifest(path):
    source = json.loads(path.read_text())
    if not isinstance(source, list) or not source:
        raise ValueError('清单必须是非空数组')
    videos = []
    seen = set()
    for item in source:
        if not isinstance(item, dict):
            raise ValueError('清单每一项必须是对象')
        ident, title = item.get('id'), item.get('title')
        if not isinstance(ident, str) or not re.fullmatch(r'[0-9]{2}', ident) or ident in seen:
            raise ValueError('视频编号必须是唯一的两位数字字符串')
        if not isinstance(title, str) or not title.strip():
            raise ValueError('每个视频必须有标题')
        seen.add(ident)
        video = (path.parent / item['video']).resolve()
        row_file = (path.parent / item['segments']).resolve()
        probe = run_json(['ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_type,codec_name', '-of', 'json', str(video)])
        duration = float(probe['format']['duration'])
        if not math.isfinite(duration) or duration <= 0 or not any(s['codec_type'] == 'video' for s in probe['streams']):
            raise ValueError(f'第 {ident} 节没有有效视频')
        raw = json.loads(row_file.read_text())
        rows = validate_rows(raw, duration)
        images = []
        for row, input_row in zip(rows, raw):
            image = (row_file.parent / input_row['screenshot']).resolve()
            with image.open('rb') as stream:
                if stream.read(2) != b'\xff\xd8':
                    raise ValueError(f'第 {ident} 节截图必须是 JPEG')
            images.append(image)
            row['time_label'] = f'{stamp(row["start"])}–{stamp(row["end"])}'
        audio = next((s['codec_name'] for s in probe['streams'] if s['codec_type'] == 'audio'), None)
        videos.append((ident, title.strip(), duration, video, rows, images, audio))
    return videos


def prepare_media(video, output, audio, duration):
    stream = output / 'stream'
    stream.mkdir()
    scale = "scale=w='min(1280,iw)':h='min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    sound = ['-c:a', 'copy'] if audio == 'aac' else ['-c:a', 'aac', '-b:a', '128k']
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(video), '-map', '0:v:0', '-map', '0:a:0?',
                    '-vf', scale, '-c:v', 'libx264', '-preset', 'fast', '-crf', '23', '-pix_fmt', 'yuv420p',
                    '-force_key_frames', 'expr:gte(t,n_forced*4)', *sound, '-hls_time', '4',
                    '-hls_playlist_type', 'vod', '-hls_flags', 'independent_segments',
                    '-hls_segment_filename', str(stream / '%05d.ts'), str(stream / 'index.m3u8')], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(video), '-frames:v', '1', '-vf', scale,
                    '-q:v', '2', str(output / 'poster.jpg')], check=True)
    playlist = stream / 'index.m3u8'
    lengths = [float(line.removeprefix('#EXTINF:').split(',', 1)[0])
               for line in playlist.read_text().splitlines() if line.startswith('#EXTINF:')]
    if not lengths or abs(sum(lengths) - duration) > .15:
        raise ValueError('播放预览的时长与原片不一致')
    if audio:
        probe = run_json(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type', '-of', 'json', str(playlist)])
        if not any(stream['codec_type'] == 'audio' for stream in probe['streams']):
            raise ValueError('播放预览缺少原片音轨')


def generate(args):
    output = args.output.resolve()
    if output.exists() or output == ROOT or ROOT in output.parents:
        raise ValueError('请选择技能目录之外的新输出目录')
    if not re.fullmatch(r'[a-z][a-z0-9-]{1,61}[a-z0-9]', args.name):
        raise ValueError('站点名使用小写字母、数字和连字符')
    player = args.hls_js.resolve()
    if not player.is_file():
        raise ValueError('请指定本机 hls.min.js 文件')
    videos = read_manifest(args.manifest.resolve())
    public = output / 'public'
    public.mkdir(parents=True)
    (output / '.gitignore').write_text('*\n')
    for filename in ('index.html', 'hub.js', 'player.js'):
        shutil.copy2(ONLINE / filename, public / filename)
    shutil.copy2(player, public / 'hls.min.js')
    shutil.copy2(ONLINE / 'worker.js', output / 'worker.js')
    page = (STATIC / 'index.html').read_text().replace('<html lang="zh-CN">', '<html lang="zh-CN" data-review-mode="online">')
    page = page.replace(' src="./video.mp4"', '').replace('打开拆解表', '打开分镜表').replace('正在连接飞书', '正在连接网站')
    page = page.replace('<script src="./app.js">', '<script src="../../hls.min.js"></script><script src="./app.js">')
    page = page.replace('</body>', '<script src="../../player.js"></script></body>')
    page = page.replace('批注会带上时间，自动回到飞书。', '批注会带上时间，并保存到线上。').replace('添加并同步', '添加批注')
    catalog, lessons = [], {}
    project = secrets.token_hex(12)
    for ident, title, duration, video, rows, images, audio in videos:
        print(f'正在准备 {ident} {title}', flush=True)
        lesson = public / 'lesson' / ident
        screenshots = lesson / 'screenshots'
        screenshots.mkdir(parents=True)
        for i, image in enumerate(images, 1):
            shutil.copy2(image, screenshots / f'{i:04d}.jpg')
        for name in ('app.js', 'style.css'):
            shutil.copy2(STATIC / name, lesson / name)
        (lesson / 'index.html').write_text(page)
        prepare_media(video, lesson, audio, duration)
        catalog.append({'id': ident, 'title': title, 'duration': duration})
        lessons[ident] = {'projectId': f'{project}:{ident}', 'title': title, 'duration': duration, 'segments': rows}
    if any(f.stat().st_size > 25 * 1024 * 1024 for f in public.rglob('*') if f.is_file()):
        raise ValueError('有单个静态文件超过 25 MiB，请缩小对应视频分段或截图')
    (output / 'data.js').write_text(''.join(f'export const {name} = {json.dumps(value, ensure_ascii=False)};\n' for name, value in [('projectTitle', args.title), ('catalog', catalog), ('lessons', lessons)]))
    config = {
        'name': args.name, 'main': 'worker.js', 'compatibility_date': datetime.now(timezone.utc).date().isoformat(),
        'workers_dev': True, 'preview_urls': False,
        'assets': {'directory': './public', 'binding': 'ASSETS', 'run_worker_first': True, 'html_handling': 'none', 'not_found_handling': 'none'},
        'durable_objects': {'bindings': [{'name': 'ROOM', 'class_name': 'ReviewRoom'}], 'code_update_strategy': {'mode': 'immediate'}},
        'migrations': [{'tag': 'v1', 'new_sqlite_classes': ['ReviewRoom']}],
    }
    (output / 'wrangler.jsonc').write_text(json.dumps(config, indent=2) + '\n')
    fd = os.open(output / '.dev.vars', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w') as secret_file:
        secret_file.write('REVIEW_KEY=' + secrets.token_urlsafe(24) + '\n')
    print(f'部署包已生成：{output}。准备过程未上传文件。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--name', required=True, help='Cloudflare Worker 名称')
    parser.add_argument('--title', default='视频批注')
    parser.add_argument('--hls-js', type=Path, required=True)
    try:
        generate(parser.parse_args())
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f'生成失败：{error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
