# 在线批注网站

用户明确要求上线、跨设备审片或多人共享批注时使用。本机飞书同步网站见 [视频批注网站](video-review.md)。在线批注和修改状态保存在云端，网页的分镜表和导出文件会读取同一份记录。

## 准备部署包

先按原有流程生成逐句时间、口播文字和对应截图。清单每项提供唯一且稳定的两位视频编号、标题、视频和分段 JSON。视频及分段路径相对于清单，分段中的 `screenshot` 相对于分段文件。示例用虚构文件名：

```json
[
  {"id":"01","title":"示例视频","video":"example.mp4","segments":"rows.json"}
]
```

分段连续覆盖视频时长，每行的截图是时间段内的 JPEG：

```json
[
  {"start":0,"end":3,"text":"示例口播。","screenshot":"screenshots/0001.jpg"}
]
```

使用 Python 3.10+、FFmpeg、FFprobe。先从 npm 安装 `hls.js` 到工作目录，避免观看时依赖外部播放器地址。填写新的站点名和技能目录之外的新输出目录：

```bash
npm install --prefix /path/to/work/player hls.js
python3 scripts/create_online_review.py \
  --manifest /path/to/work/videos.json \
  --output /path/to/work/review-site \
  --name example-review \
  --title '视频批注' \
  --hls-js /path/to/work/player/node_modules/hls.js/dist/hls.min.js
```

脚本只生成部署包。视频使用带声音的分段预览，截图随在线分镜表读取。输出目录的 `.dev.vars` 保存独立分享路径所需的密钥，保留在项目私有目录。多人可用同一个链接查看和编辑批注。

## 发布与核验

```bash
cd /path/to/work/review-site
npx wrangler whoami
npx wrangler dev --ip 127.0.0.1
```

用命令返回的本机域名和 `.dev.vars` 中的 `REVIEW_KEY` 打开 `/r/<REVIEW_KEY>/`。本机预览确认后，在用户已授权上线的范围内运行：

```bash
npx wrangler deploy --secrets-file .dev.vars
```

正式地址在命令返回的域名后加 `/r/<REVIEW_KEY>/`。给同事的链接可加 `#01` 直接选中第 01 节。域名根目录不展示素材。需要内地访问时，可为同一个 Worker 加用户自有的子域名，逐项实测页面、视频分段和批注接口，保留两个入口共用的批注数据。

验证播放和带声音跳转、时间与分镜匹配、输入框收起后的草稿、批注增删改、状态双向切换及重新打开后的状态。验证多视频切换和整站 CSV 导出时，确认不同视频的批注各自归位。清理测试批注后回读正式项目。

## 后续换片与加批注

复用站点名、数据存储绑定、分享路径和视频编号。换片前导出既有批注，核对新旧口播时间轴。时轴或分段有变化时，同步更新截图和分段；有旧批注时先逐条对应新位置。用不同的媒体路径区分版本，再验证播放器与分镜表读到同一版。

从修改表补批注时，将替换口播放到原句位置，新增口播放到已确认的插入点，原文与飞书文档定位链接一起保存在批注里。

GitHub 仓库只提交模板、生成脚本、说明和虚构测试。部署包、原视频、真实截图、分段、批注、文档地址与密钥保留在私有项目目录。
