# 双栈旁路网关的 IPv6 透明代理

适用于已有 IPv4 管理网络、单网卡、上游提供原生 IPv6 的 Debian 13 客户端。新安装和原有 IPv4 配置默认保持关闭。开启后，网关接管发往公网单播地址 `2000::/3` 的 TCP，UDP 跟随面板的 UDP 开关。游戏、QUIC 和 UDP DNS 测试需要开启 UDP。此功能不提供纯 IPv6 安装、NAT64、跨网段转发或 ICMP 代理。

## 开启前

1. 确认网关有可用的公网 IPv6 地址、同链路前缀和默认路由。运行 `ip -6 addr show scope global`、`ip -6 route show default`。如果旧版 systemd-networkd 配置禁用了路由通告，先按实际网络配置 IPv6。使用上游路由通告时，在网关自己的网络配置中设定 `IPv6AcceptRA=yes`，在 `[IPv6AcceptRA]` 段设置 `UseDNS=no` 和 `UseDomains=no`。请通过虚拟机控制台确认网络生效，再启用代理。
2. 需要访问纯 IPv6 目标时，所用节点必须具备 IPv6 出口。节点入口可以走 IPv4，出口需要原生 IPv6 或其他可用的 IPv6 上游。若某个节点只有 IPv4 出口，请将需要访问纯 IPv6 目标的服务改选双栈节点。程序保留用户的节点选择，不会自动更换地区。
3. 确认终端的 **公网 IPv6 流量经过这台网关**。仅修改 IPv4 网关或 DNS 无法改变 IPv6 默认路由。先选一台设备测试，将 IPv6 下一跳设为网关同一链路上的地址，DNS 可继续用网关的 IPv4 地址。Linux 可用 `ip -6 route get 2606:4700:4700::1111` 核实下一跳。无法手动设置的设备需要在主路由规划路由通告或独立测试网段。本项目不会在整个局域网抢发默认路由。

## 开关和检查

登录客户端面板，打开「概览 → IPv6 调试」。打开代理总开关后，可选择是否启用双栈。页面列出默认节点、出口地址、网关默认路由、监听、转发规则和 AAAA 状态。切换双栈会重启代理和 DNS，现有连接可能短暂中断。关闭双栈保留 IPv4 代理。终端上手动添加的 IPv6 路由需另行撤销。

点击「重新检测」会用临时的本机回环监听和当前 VLESS 配置访问 Cloudflare 的固定 HTTPS 测试地址，分别检查 IPv4 和 IPv6。探测不切换节点，不使用第三方 DNS 结果作为出口证明。即使节点域名没有 AAAA，它也可能通过 IPv4 隧道提供 IPv6 出口。探测失败也可能源于测试站受限。

- 开启双栈、切换默认节点时会检测。开启期间每 5 分钟复查一次，默认节点与正在使用的固定分流节点去重后单次最多检查 5 个。若修改分流，可手动重新检测。
- 默认节点仅 IPv4 通过时，SmartDNS 暂停向使用网关 DNS 的终端提供 AAAA。双栈站点使用 IPv4，纯 IPv6 站点无法经该节点访问。两个出口都失败时会显示异常。检测恢复后自动重新允许 AAAA。
- 默认节点支持双栈而固定分流节点缺少 IPv6 时，按具体域名和 GeoSite 中可枚举的域名设置 AAAA 例外。IP、设备、正则等无法直接映射到域名的规则不在此范围内。全局回退时国内和其他节点也会受到影响。
- 回退不修改代理节点、设备名单和直连策略。终端内置 DoH、直接访问 IPv6 字面地址和已有 DNS 缓存可能绕开 DNS 回退。面板会提示纯 IPv6 目标不可用，不会拦截 HTTPS 请求插入错误页面。
- 恢复旧版前，请先关闭双栈并撤销终端手动添加的 IPv6 路由。

也可以在客户端以 root 执行以下命令。

```bash
/opt/de_GWD/ui-ipv6 on
/opt/de_GWD/ui-ipv6 status
```

也可以在配套源码目录执行 `bash client --ipv6 on`、`bash client --ipv6 status` 和 `bash client --ipv6 off`。状态中的 `enabled` 表示保存的开关，`listeners` 表示监听就绪，`rules` 表示防火墙表和策略路由已加载，`aaaa` 表示 SmartDNS 的 AAAA 屏蔽已关闭。全部为 true 后仍需在实际终端验收。

在经过网关的 Linux 终端执行以下检查。将示例 DNS 地址改为实际网关地址。

```bash
dig @10.0.0.1 www.baidu.com A +short
dig @10.0.0.1 www.baidu.com AAAA +short
dig @10.0.0.1 www.cloudflare.com AAAA +short
curl --noproxy '*' -6 -fsS --max-time 12 'https://[2606:4700:4700::1111]/cdn-cgi/trace'
dig -6 @2606:4700:4700::1111 www.cloudflare.com AAAA +short +tries=1 +time=5
```

在网关运行 `nft list chain ip6 mygwd6 proxy` 和 `nft list chain ip6 mygwd6 dispatch`，对比探测前后的计数并确认回显出口。计数表示进入代理的流量，最终节点由 Xray 规则选择。纯数字地址测试能避免域名被重新解析为 IPv4。DNS 缓存、浏览器安全 DNS、手机蜂窝网络和其他 IPv6 默认路由都会影响结果。

关闭时先把测试设备的 IPv6 默认路由恢复为上游路由器，再运行以下命令。

```bash
/opt/de_GWD/ui-ipv6 off
/opt/de_GWD/ui-ipv6 status
```

若上游更换了 IPv6 前缀，先核实网关新地址和默认路由，再重新运行 `/opt/de_GWD/ui-ipv6 on` 并更新设备地址。启动时会等待路由通告。若 IPv6 启动失败，请查看 `journalctl -u iptables-proxy`，检查 IPv4 和 IPv6 状态，必要时用 `off` 恢复。关闭 AAAA 不会清除终端已有缓存，也不能阻止终端使用其他路由。

## 国内 DNS 设置

使用网关进行双栈分流时，终端 DNS 只需填写网关的局域网 IPv4 地址，例如 `10.0.0.1`。查询 A 和 AAAA 均可通过 IPv4 发送。客户端概览的「DNS 国内」可逐行填写 `223.5.5.5` 和 `223.6.6.6`，保留原有境外 DoH。如果网关已有可用的 IPv6 路由，也可另加一行 `2400:3200::1`。自定义端口时写成 `[2400:3200::1]:53`。建议保留至少一个可达的 IPv4 上游，防止 IPv6 网络故障时无法解析。避免把公网解析器配置成终端的备用 DNS，以免绕过分流和 AAAA 回退。

查看[双栈规则维护](rule-updates.md#双栈规则维护)了解 GeoIP 地址库检查和恢复方式。

## 分流与兼容

- 使用专用 nftables 表 `ip6 mygwd6`、标记 `0x6d09`、优先级 106 和路由表 226。规则只接管网关本机和同链路来源。回包、标记 255 的代理出口、本机地址、局域网目的、组播和链路本地地址不接管。保留全机 IPv6 forwarding 设置，不需要启用内核全局转发。
- 从当前 Xray 的 `geoip.dat` 提取 CN IPv6 前缀。两个回环入口分别接收普通目标和中国地址，保留原目标分类。已有服务、游戏主机和自定义路由优先，之后依次应用设备名单、域名名单和国内直连。国内直连通过网关本机的 freedom 出口。IPv4 继续使用原来的 iptables 和 ipset 规则。
- 游戏主机可分别填写固定 IPv4、IPv6。IPv6 临时地址会变化，设备规则只匹配实际填写的地址。域名策略依赖内核识别域名，不能保证识别加密域名或全部 QUIC 连接。
- 开启前验证内核配置和防火墙语法，监听和路由就绪后开放 AAAA。更新或重新生成节点时保留已启用的监听。切换失败会恢复原文件并尝试重启旧服务。独立的 IPv6 规则加载失败时保留已经建立的 IPv4 规则。

## 可选的服务器 IPv6 入口

只有希望 **通过 IPv6 连接节点本身** 时才需要开启。先向服务商确认已分配公网 IPv6 和默认路由，并检查 IPv6 防火墙及安全组。确认服务端可以通过数字 IPv6 地址访问外网后，在服务端使用对应版本的源码执行以下操作。

```bash
install -d -m 0755 /etc/mygwd
touch /etc/mygwd/ipv6-listen
bash server --update
nginx -t
ss -6 -lnt
```

这会给标准 WebSocket + TLS 入口和项目生成的 HTTP 监听添加 IPv6，保留现有端口和 IPv4 监听。先从外部验证 IPv6 HTTPS 和证书，再为节点域名配置 AAAA。若要撤销，先移除节点域名 AAAA，等待缓存过期后移除上述标记文件，再更新服务端。入口监听不能替代服务商的 IPv6 出口路由。

## 开发验证

在装有该项目 Xray 的 Debian 13 测试机上，以 root 运行 `python3 tests/integration/ipv6_gateway.py`。测试在独立网络命名空间内创建模拟终端和出口，覆盖 TCP、UDP、国内地址、默认代理、设备例外、关闭 UDP、清理、冲突和 IPv4 规则保留。测试使用临时身份，不读取节点凭据。普通单元测试使用 `python3 -B tests/test_ipv6_proxy.py`。
