<?php
require_once __DIR__ . '/auth.php';
if (!$auth) { header('Location: index.php'); exit; }
header('Cache-Control: no-store');
?>
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <meta name="gwd-csrf" content="<?= htmlspecialchars($_SESSION['service_csrf'], ENT_QUOTES, 'UTF-8') ?>">
  <title>IPv6 调试 · 寒月</title>
  <link rel="stylesheet" href="css/routing.css"><link rel="stylesheet" href="css/ipv6.css">
  <script src="js/ipv6.js" defer></script>
</head>
<body class="routing-page">
  <aside class="route-sidebar">
    <a class="route-brand" href="index.php"><span class="brand-moon">☾</span> 寒月 <small>网络控制台</small></a>
    <nav aria-label="主导航">
      <a href="index.php">概览</a><a href="ipv6.php" aria-current="page">IPv6 调试</a>
      <a href="routing.php">服务分流</a><a href="nodeMAN.php">节点管理</a>
      <a href="listBW.php">黑白名单</a><a href="update.php">系统维护</a>
    </nav>
  </aside>
  <main class="route-main">
    <header class="route-heading">
      <div><div class="eyebrow">网络诊断</div><h1>IPv6 调试</h1>
        <p>检查网关、透明代理和当前节点的实际出口。</p></div>
      <button id="probe" class="button button-light" disabled>重新检测</button>
    </header>
    <section class="setting">
      <div><h2 id="title">IPv4 + IPv6 双栈</h2><p id="summary" role="status" aria-live="polite">正在读取网关状态…</p></div>
      <button type="button" role="switch" id="toggle" aria-labelledby="title" aria-checked="false" disabled><span></span></button>
    </section>
    <p id="notice" hidden role="alert"></p>
    <section class="diagnostics">
      <div><h2>节点出口</h2>
        <dl><dt>默认节点</dt><dd id="node">—</dd>
        <dt>IPv4 出口</dt><dd id="ipv4">—</dd>
        <dt>IPv6 出口</dt><dd id="ipv6">—</dd>
        <dt>上次检测</dt><dd id="checked">—</dd></dl>
      </div>
      <div><h2>网关状态</h2>
        <dl><dt>代理总开关</dt><dd id="proxy">—</dd>
        <dt>公网地址与默认路由</dt><dd id="interface">—</dd>
        <dt>IPv6 监听</dt><dd id="listeners">—</dd>
        <dt>IPv6 转发规则</dt><dd id="rules">—</dd>
        <dt>DNS 的 AAAA 记录</dt><dd id="aaaa">—</dd></dl>
      </div>
    </section>
    <section class="setting">
      <div><h2>中国 IPv6 地址库</h2>
        <p id="geo-status">正在核对防火墙与 GeoIP 数据…</p>
        <p id="geo-source"></p>
        <p>每天 04:00 随分流规则更新。更新失败时会保留上一版数据并尝试恢复服务。</p>
      </div>
      <a href="routing.php#refresh-rules" class="button button-light">管理规则</a>
    </section>
    <section class="route-guide">
      <h2>节点不支持 IPv6 时怎么办？</h2>
      <p>保留当前节点。网关会暂停返回 IPv6 地址，双栈网站改用 IPv4。纯 IPv6 目标无法通过该节点访问。固定分流节点单独检测，只对匹配的域名调整解析。</p>
      <p>开启双栈后每 5 分钟检测一次。重新检测会按结果更新 DNS，已缓存的地址可能要等到过期。终端需使用本机 DNS，公网 IPv6 路由也要经过本机。</p>
      <p>关闭双栈会保留 IPv4 代理。若终端手动添加了指向本机的 IPv6 路由，请同步撤销。</p>
    </section>
    <a href="index.php" class="button button-light">返回概览</a>
  </main>
</body></html>
