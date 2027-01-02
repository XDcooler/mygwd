(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const toggle = el('toggle'), probe = el('probe');
  let busy = false, state;
  function warn(message) {
    el('notice').textContent = message;
    el('notice').hidden = !message;
  }
  function field(id, label, ok) {
    el(id).textContent = label;
    el(id).dataset.ok = ok === undefined ? '' : String(ok);
  }
  function show(data) {
    for (const key of ['proxy', 'enabled', 'rules', 'listeners', 'aaaa']) {
      if (typeof data[key] !== 'boolean') throw Error('未收到完整状态，请重试。');
    }
    state = data;
    const issues = [];
    toggle.setAttribute('aria-checked', String(data.enabled));
    field('node', data.node);
    for (const id of ['ipv4', 'ipv6']) {
      field(id, data[id] || (data.checked ? '未通过' : '待检测'), data.checked ? !!data[id] : undefined);
    }
    field('checked', data.checked ? new Date(data.checked * 1000).toLocaleString('zh-CN') : '尚未检测');
    field('proxy', data.proxy ? '已开启' : '未开启', data.proxy);
    field('interface', data.interface ? data.interface + ' · 就绪' : '未就绪', !!data.interface);
    for (const key of ['listeners', 'rules']) {
      field(key, data[key] ? '已就绪' : '未加载', data.enabled ? data[key] : undefined);
    }
    field('aaaa', data.aaaa ? '允许' : '已暂停');
    const geo = data.geoip;
    const stamp = geo?.updated ? new Date(geo.updated).toLocaleString('zh-CN') : '';
    field('geo-source', geo ? [geo.source, geo.commit, stamp].filter(Boolean).join(' · ') : '');
    const count = geo?.count ? geo.count.toLocaleString('zh-CN') + ' 条前缀 · ' : '';
    field('geo-status', count + (!geo ? '缺少可核对的规则信息' : geo.synced === true ?
      '与防火墙覆盖范围一致' : geo.synced === false ? '规则校验未通过' : '规则未加载'));
    if (geo?.synced === false) issues.push('IPv6 地址库校验未通过，请在服务分流页面检查更新状态。');
    let summary = '已关闭双栈，使用 IPv4 代理';
    if (!data.proxy) summary = '请先在概览中开启代理';
    else if (data.enabled) {
      if (!data.interface || !data.rules || !data.listeners) summary = '双栈未就绪，请检查网关状态';
      else if (!data.checked) summary = '双栈已开启，请检测节点出口';
      else if (data.mode === 'unreachable') summary = '两个出口均未通过检测，请检查节点连接';
      else if (data.mode === 'fallback') summary = data.aaaa ? 'IPv6 出口不可用，回退尚未确认' : '已回退至当前节点的 IPv4 代理';
      else if (!data.aaaa) summary = '已开启双栈，AAAA 仍暂停，请重新检测';
      else summary = data.ipv4 ? '双栈已开启，两个出口均可用' : 'IPv6 可用，IPv4 出口未通过检测';
    }
    if (!data.interface) issues.push('网关缺少公网 IPv6 地址或默认路由。');
    if (data.checked && !data.ipv6) issues.push('当前节点的 IPv6 探测失败，纯 IPv6 目标可能无法访问。不会自动更换节点。');
    if (data.checked && Date.now()/1000 - data.checked > 660) issues.push('检测结果已超过 11 分钟，建议重新检测。');
    if (data.enabled && data.proxy && data.aaaa && data.pins?.length) {
      for (const pin of data.pins) issues.push('固定分流节点 ' + pin.node + (pin.mode === 'fallback' ? ' 仅 IPv4 检测通过。' : ' 两个出口均未通过检测。'));
      issues.push('已对 ' + data.domainCount + ' 个匹配域名暂停 AAAA。纯 IPv6 目标可能不可用。');
    }
    if (data.limited) issues.push('单次最多检测 5 个不同节点，部分分流节点未检测。');
    el('summary').textContent = summary;
    warn(issues.join('\n'));
  }
  async function request(mode) {
    if (busy) return;
    busy = true;
    toggle.disabled = probe.disabled = true;
    warn('');
    el('summary').textContent = mode === 'status' ? '正在读取网关状态…' :
      mode === 'check' ? '正在检测节点出口…' : '正在应用设置，请稍候…';
    try {
      const response = await fetch('act/ipv6.php', {
        method: 'POST', cache: 'no-store', credentials: 'same-origin',
        headers: {'X-GWD-CSRF': document.querySelector('meta[name=gwd-csrf]').content},
        body: new URLSearchParams({mode})
      });
      if (!response.ok) throw Error(response.status === 403 ? '请重新登录面板。' : '操作未确认，请刷新查看实际状态或检查服务日志。');
      show(await response.json());
    } catch (e) {
      state = null;
      el('summary').textContent = '当前状态未确认';
      warn(e.message);
    } finally {
      busy = false;
      toggle.disabled = !state?.proxy || (!state.enabled && !state.interface);
      probe.textContent = state ? '重新检测' : '刷新状态';
      probe.disabled = false;
    }
  }
  toggle.addEventListener('click', () => {
    if (!state || busy || toggle.disabled) return;
    const mode = state.enabled ? 'off' : 'on';
    if (window.confirm((mode === 'on' ? '开启' : '关闭') + '双栈会短暂重启代理与 DNS 服务。确认继续？')) request(mode);
  });
  probe.addEventListener('click', () => request(state ? 'check' : 'status'));
  request('status');
})();
