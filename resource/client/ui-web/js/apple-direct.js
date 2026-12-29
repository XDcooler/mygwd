(function ($) {
  'use strict';
  $(function () {
    const on = $('#buttonOnAPPLE');
    const off = $('#buttonOffAPPLE');
    const buttons = $('#buttonOnAPPLE, #buttonOffAPPLE');
    const status = $('#appleDirectStatus');
    let pending = false;

    function display(enabled) {
      on.attr('aria-pressed', String(enabled))
        .attr('class', 'btn btn-' + (enabled ? 'success' : 'outline-secondary') + ' btn-sm mt-1')
        .attr('title', enabled ? '点击关闭 Apple 直连' : '点击开启 Apple 直连');
      off.attr('aria-pressed', String(!enabled))
        .attr('class', 'btn btn-' + (enabled ? 'outline-secondary' : 'success') + ' btn-sm mt-1');
      status.attr('class', 'sr-only').text(enabled ? 'Apple 直连已开启' : 'Apple 直连已关闭');
    }

    function change(enabled) {
      if (pending) return;
      pending = true;
      buttons.prop('disabled', true).attr('aria-busy', 'true');
      const loading = $(enabled ? '#buttonOnAPPLEloading' : '#buttonOffAPPLEloading');
      loading.attr('class', 'spinner-border spinner-border-sm');
      status.text('正在应用 Apple 直连设置');
      $.post(enabled ? './act/onAPPLE.php' : './act/offAPPLE.php', {}, null, 'json')
        .done(function (result) {
          if (!result || typeof result.appleDirect !== 'boolean') {
            status.attr('class', 'text-danger small').text('Apple 直连状态未确认，请刷新后重试。');
            return;
          }
          display(result.appleDirect);
        })
        .fail(function () {
          status.attr('class', 'text-danger small').text('Apple 直连操作失败，请查看页面错误提示。');
        })
        .always(function () {
          pending = false;
          buttons.prop('disabled', false).attr('aria-busy', 'false');
          loading.removeClass('spinner-border spinner-border-sm');
        });
    }

    display(on.attr('aria-pressed') === 'true');
    on.click(function () { change(on.attr('aria-pressed') !== 'true'); });
    off.click(function () { change(false); });
  });
})(jQuery);
