# Videocheck

一个面向 Codex / Agent 的视频拆解技能：把本地视频、网页视频或下载后的成片，按口播半句或短句拆分，并整理成飞书 Docx 文档里的三列表格。

表格固定为：

1. 时间段
2. 口播内容和当前画面截图
3. 修改意见（留空）

## 安装

将本仓库克隆到 Codex 技能目录：

```bash
git clone https://github.com/huangbai-AI/videocheck.git ~/.codex/skills/videocheck
```

重新启动 Codex，或让 Codex 重新加载技能列表。

## 使用

可以直接说：

> 使用 videocheck，把这个视频拆成飞书文档里的分镜修改表。

## 依赖

- `ffmpeg` / `ffprobe`：读取视频信息、抽取音频和截图
- 可用的语音转写与 OCR 能力
- 已登录并具备文档写入权限的飞书工具

具体行为和质量要求见 [SKILL.md](./SKILL.md)。

## 许可

[MIT](./LICENSE)
