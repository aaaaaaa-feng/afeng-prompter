# 部署与维护

一台运行 Linux 的主机保存稿件和阅读进度。电脑和平板通过浏览器访问同一服务。Python 需要 3.11 或更高版本。没有图形桌面也可以运行。主机休眠会中断访问。

## 先试本机

从仓库根目录执行下面两条命令。首次运行会创建 `app/data/state.json`，运行账号需要有写权限。使用普通用户即可。

```sh
python3 --version
python3 -IB app/server.py
```

默认编辑台为 `http://127.0.0.1:8716/edit`。在另一台设备输入这个地址会访问那台设备自己。确认本机能用后按 Ctrl+C 退出，再配置网络。同一稿库只运行一个服务进程。

## 配置局域网

```sh
ip -4 addr
ip -4 route
```

找和提词屏在同一网络的接口。下面是一条示例路由，表示网卡为 wlan0，直连网段为 192.168.1.0/24，主机地址为 192.168.1.50。

```text
192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.50
```

```sh
AFENG_INTERFACE=wlan0 AFENG_NETWORK=192.168.1.0/24 python3 -IB app/server.py
```

| 环境变量 | 默认值 | 作用 |
| --- | --- | --- |
| AFENG_INTERFACE | lo | 读取指定 Linux 网卡的主 IPv4 地址 |
| AFENG_NETWORK | 127.0.0.0/8 | 限定监听地址和允许访问的来源网段，填网络地址和前缀 |
| AFENG_PORT | 8716 | 服务端口，指定其他端口时同步修改网址和 CLI 配置 |

选择覆盖所需设备的最小可信网段。仅接受 IPv4 回环网段及 10/8、172.16/12、192.168/16 内的子网。接口暂时没有匹配地址时服务会等待网络变化。地址变化后重新查看日志或编辑台二维码。

### 访问边界
编辑台、稿库和遥控没有账号鉴权。任何能访问该服务的同网段客户端都可以读取或改变内容。HTTP 传输没有加密。请勿开放到公网、访客网络或不受信任的共享网络。不要给路由器配置公网端口转发。按需仅允许可信设备访问所选端口。

## 用 systemd 随用户会话启动

示例单元假定仓库位于 `~/afeng-prompter`，系统 Python 在 `/usr/bin/python3`。如果路径不同，请先修改单元中的 WorkingDirectory 和 ExecStart。安装前先停下前台进程。

```sh
cd ~/afeng-prompter
/usr/bin/python3 --version
mkdir -p ~/.config/systemd/user
test -e ~/.config/afeng-prompter.env || install -m 600 deploy/example.env ~/.config/afeng-prompter.env
```

编辑 `~/.config/afeng-prompter.env`，填入网卡和网段。保留默认配置只会在本机监听。配置文件每行使用 `变量名=值`。

```sh
install -m 644 deploy/afeng-prompter.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now afeng-prompter.service
systemctl --user status afeng-prompter.service
journalctl --user -u afeng-prompter.service -n 30 --no-pager
```

修改环境文件后执行 `systemctl --user restart afeng-prompter.service`。用户服务通常随登录会话启动。如需开机后无人登录也运行，可根据主机管理策略为该用户启用 linger，并在重启后检查服务状态。

## Mac 可选的 SSH 转发

平板可以一直直连 Linux。Mac 浏览器也可直连。如果使用仓库中的命令行推稿脚本，脚本只访问本机。远端服务可在 Mac 另开终端建立转发，替换示例中的账号和 IP。

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8716:192.168.1.50:8716 user@192.168.1.50
```

保持该终端打开。此时 Mac 可访问 `http://127.0.0.1:8716/edit`，转发目标是 Linux 服务实际监听的 IP。若仅用 Linux 回环模式，把转发目标改成 127.0.0.1，平板仍不能直连。自定义端口时使本地端口、服务端口和 AFENG_PORT 保持一致。

## 备份和更新

先等录制结束。下例用于前面的用户服务安装方式。备份放在仓库外，避免跟踪私人正文。确认备份成功后才更新。

```sh
cd ~/afeng-prompter
systemctl --user stop afeng-prompter.service
backup="$HOME/afeng-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$backup" &&
cp -p app/data/state.json "$backup/" &&
cmp app/data/state.json "$backup/state.json" &&
git rev-parse HEAD > "$backup/revision.txt"
```

```sh
git status --short
git pull --ff-only
systemctl --user start afeng-prompter.service
```

检查稿件数量、阅读位置和两端连接。恢复时先停服务，另存现状，再用同一备份中的代码版本和 JSON 恢复。浏览器里尚未保存的草稿不在服务端备份内。不要把含稿件的数据文件附在公开 Issue 中。

## 从哪里排查

| 现象 | 先检查 |
| --- | --- |
| 日志一直显示 Waiting | 比对网卡名称、主 IPv4 和网段，检查网卡是否已连接 |
| Linux 能打开，平板不能 | 查看终端实际打印的地址，排除只监听回环、访客 Wi-Fi 隔离、休眠或防火墙拦截 |
| 页面空白、脚本没运行 | 在 Safari 新标签页打开同一主机的 `/simple`，确认首屏正文和原生按钮 |
| 连接正常但稿子没变 | 「保存」只入库。点「推送上屏」，核对段号和连接提示 |
| 页码和预期不同 | 检查是否同时开了多个提词屏，关闭多余预览，等待完整读屏上报实际排版 |
| 更新后按钮仍是旧版 | 刷新编辑台和提词屏。改过 app.js 时也要重新构建前端 |
