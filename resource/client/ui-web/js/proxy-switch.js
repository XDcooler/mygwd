(function ($) {
  'use strict';
  $(function () {
    const restart = $('#buttonProxyRestart');
    const stop = $('#buttonProxyStop');
    const label = $('#proxyStatus');
    const selected = $('#nodeTable [data-selected="true"]');
    let busy = false;
    let state = 'unknown';
    let timer;
    let revision = 0;

    function probe() {
      const current = revision;
      const local = $.get('./act/testBaidu.php', function (data) {
        if (current === revision) $('#testBaidu').text($.trim(data) === 'ONLINE' ? '✓ 国内线路畅通' : '✗ 国内线路不通');
      });
      const foreign = state === 'on' && $.get('./act/testGoogle.php', function (data) {
        if (current === revision) $('#testYoutue').text($.trim(data) === 'ONLINE' ? '✓ 国外线路畅通' : '✗ 国外线路不通');
      });
      $.when(local, foreign).always(function () {
        if (current === revision) timer = setTimeout(probe, 5000);
      });
    }

    function render(result) {
      state = result && ['on', 'off', 'partial'].includes(result.state) ? result.state : 'unknown';
      const on = state === 'on';
      const off = state === 'off';
      label.text({on: '代理已开启', off: '代理已关闭 · 直连', partial: '代理状态异常', unknown: '状态未知，请刷新'}[state]);
      $('#proxyIcon').attr('class', 'fas fa-' + (on ? 'toggle-on' : off ? 'toggle-off' : 'exclamation-triangle'));
      restart.text(off ? '开启代理' : '重启代理').prop('disabled', false);
      stop.prop('disabled', off);
      selected.toggleClass('btn-success', on).toggleClass('btn-outline-secondary', !on).text(on ? '使用中' : '已选');
      const udp = on && result.udp === true;
      $('#buttonOnUDP').toggleClass('btn-success', udp).toggleClass('btn-outline-secondary', !udp);
      $('#buttonOnUDP, #buttonOffUDP').prop('disabled', !on);
      $('#testYoutue').text(on ? '正在检查国外线路…' : off ? '直连模式' : '代理状态未确认');
      $('#buttonProxyLoading').removeClass();
      busy = false;
      probe();
    }

    function request(action) {
      if (busy) return;
      busy = true;
      revision++;
      clearTimeout(timer);
      restart.prop('disabled', true);
      stop.prop('disabled', true);
      $('#buttonOnUDP, #buttonOffUDP').prop('disabled', true);
      $('#buttonProxyLoading').attr('class', 'spinner-border spinner-border-sm ml-2');
      label.text(action === 'proxyStatus' ? '正在检查代理…' : action === 'proxyStop' ? '正在关闭代理…' : '正在启动代理…');
      $.post('./act/' + action + '.php', {}, null, 'json')
        .done(render)
        .fail(function () {
          if (action === 'proxyStatus') return render(null);
          $.post('./act/proxyStatus.php', {}, null, 'json').done(render).fail(function () { render(null); });
        });
    }

    restart.on('click', function () { request('proxyRestart'); });
    stop.on('click', function () { request('proxyStop'); });
    $(window).on('pageshow', function (event) {
      if (event.originalEvent.persisted) request('proxyStatus');
    });
    request('proxyStatus');
  });
})(jQuery);
