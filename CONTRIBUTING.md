# 开发与发布

开始前先读 [当前进度](docs/STATUS.md) 和 [实现原理](docs/ARCHITECTURE.md)。本项目优先保证分段录制的可控性、低资源占用和本地可运行。

## 修改入口

| 需求 | 文件和函数 |
| --- | --- |
| 编辑、自动分段、字体和控制 | app/www/edit.html、read.html、app.css、app.js 中的 paragraphs、accept 和 paint |
| 断句和翻页 | app/server.py 的 parse_script、plan、plain_starts 及 app.js 的 fitParagraph、pageCut |
| 分段播放、计时和进度 | app/server.py 的 current、Desk.apply、schedule_stop 及 app.js 的 position |
| 无脚本读屏 | app/server.py 的 basic_panel、form_action 和 app/www/plain.css |
| 局域网监听、页面、持久化 | app/server.py 的 address、run、request、page 和 write |
| Agent | skills/afeng-prompter 下的 SKILL.md、agents/openai.yaml 与 scripts/prompter.py |

## 开发验证

在仓库根目录使用 Python 3.11+。编辑 app.js 后必须更新 reader.bundle.js。已有构建产物可直接运行。不要手改压缩文件。开发机如已安装 npm，可按下面的方式在临时目录安装同一版本的构建工具。

```sh
tools=$(mktemp -d)
npm install --prefix "$tools" --no-save esbuild@0.28.2
ESBUILD="$tools/node_modules/.bin/esbuild" sh qa/build-reader.sh
git diff --stat
```

运行核心测试，覆盖编辑、控制、推稿和无脚本表单。它使用临时目录和随机回环端口，不会修改正常服务的稿库。

```sh
python3 -B qa/isolated.py python3 -B qa/flows.py
python3 skills/afeng-prompter/scripts/prompter.py check examples/sample.txt
```

有 macOS 图形会话和 Swift 工具链时，再运行 WebKit 测试。测试使用临时网站数据和合成稿件，动画验证会创建小型、不可交互的测试窗口。截图写入被忽略的 evidence 目录。不要把测试脚本指向正在使用的编辑台。

```sh
python3 -B qa/isolated.py swift qa/reader.swift
python3 -B qa/isolated.py swift qa/slides.swift
```

## 发布前检查

1. 复现问题，添加能在旧版失败的最小用例。普通稿、带标记稿和历史稿均应可用。
2. 检查翻页后拼回的正文，在放大、旋转和刷新后无缺漏。先播第一段，切第二段后保持静止，手动播放后停在第二段末行。检查倒计时中切段、暂停、重播和回退。
3. 在临时 Linux 目录测试首启、读取、存稿、重启恢复和相同稿件重复推送。涉及部署时先独立备份正式数据。
4. 更新 README、对应说明和 [版本记录](docs/STATUS.md)。说明实测环境及未覆盖的情况，保留上一版回退路径。
5. 逐文件检查 `git diff --cached`、`git diff --cached --check` 和 `git status --short`。不得提交真实稿件、状态文件、局域网配置、个人路径、凭证、运行日志或未审查截图。
6. 发布后核对远端默认分支、提交版本及可见性。从干净克隆复测。代码发布和个人服务器部署是独立操作。

报告问题请提供脱敏的最小示例、预期结果、实际结果和浏览器环境。无需公开真实稿件或局域网地址。
