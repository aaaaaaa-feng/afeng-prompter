# 用 Agent 标注、校对和推稿

网页可以独立工作。需要让 Agent 参与时，复制仓库的 [skills/afeng-prompter](../skills/afeng-prompter) 整个目录到你的 Agent 技能目录，再让 Agent 重新加载技能。以下是 Codex 的安装示例，已有同名技能时先人工比对，避免覆盖自己的修改。

```sh
mkdir -p ~/.codex/skills
test -e ~/.codex/skills/afeng-prompter || cp -R skills/afeng-prompter ~/.codex/skills/
```

## 给 Agent 的指令示例

> 用 $afeng-prompter 给这篇口播稿标停顿，保留原文和段落。另存一份可直接粘贴的文本，校对后交给我，先别推送。

> 把校对过的稿子推到提词屏并保持暂停，告诉我服务是否收到、平板是否回报。

## 命令行

在仓库根目录运行。校对可离线完成。其他命令连接本机 127.0.0.1，默认端口为 8716。服务在另一台机器时见 [SSH 转发](DEPLOYMENT.md#mac-可选的-ssh-转发)。

```sh
cli=skills/afeng-prompter/scripts/prompter.py
python3 "$cli" check examples/sample.txt
python3 "$cli" status
python3 "$cli" list
```

| 参数 | 效果 |
| --- | --- |
| `check marked.txt --source clean.txt` | 去除标记后按非空行核对原稿，忽略行首尾空白。报告标记数量和需复查的长意群 |
| `save marked.txt --title "试录"` | 保存到稿库，保留当前提词屏 |
| `push marked.txt --source clean.txt --title "试录"` | 比对后保存并切换到该稿。没有对照稿可省略 --source |
| `list 试录` | 按标题查找稿件 ID |
| `recall 稿件ID` | 选历史稿，从第一段开始暂停 |

正文文件使用 UTF-8。文件参数填 `-` 可从标准输入读取。同标题、同正文的稿件会复用。屏幕已经是同一版本时再次推送不会把录制位置拉回开头。需要重新开始时使用 recall。遇到超时先查 status 和 list，避免重复提交。

## 如何解读结果

- `verified` 表示脚本已重新读取稿库并核对保存结果。push 和 recall 还会核对上屏正文和标记位置。
- `rendered` 是完整提词页对当前稿件版本及段号的回报数，按来源地址统计，不能据此识别具体设备或证明用户亲眼看到。
- `simple_requests` 只说明简洁版发出了请求。`page.measured` 表示完整读屏已上报分页，滚动模式下 page 为空。
- `check` 只能核对文字和格式。意群是否合理需要作者或 Agent 判断。根据所用 Agent 的数据处理方式自行决定是否提供敏感稿件。
