(function () {
  'use strict';

  var root = document.documentElement;
  var button = document.querySelector('[data-theme-toggle]');
  var icon = document.querySelector('[data-theme-icon]');
  var label = document.querySelector('[data-theme-label]');
  var colorMeta = document.querySelector('meta[name="theme-color"]');

  function renderTheme(theme) {
    var isDark = theme === 'dark';
    root.dataset.theme = isDark ? 'dark' : 'light';
    if (button) {
      button.setAttribute('aria-label', 'Switch to ' + (isDark ? 'light' : 'dark') + ' mode');
      button.setAttribute('aria-pressed', String(isDark));
      button.title = 'Switch to ' + (isDark ? 'light' : 'dark') + ' mode';
    }
    if (icon) icon.textContent = isDark ? '☀' : '☾';
    if (label) label.textContent = isDark ? 'Light mode' : 'Dark mode';
    if (colorMeta) colorMeta.setAttribute('content', isDark ? '#211c19' : '#4b2f22');
  }

  renderTheme(root.dataset.theme || 'light');
  if (button) {
    button.addEventListener('click', function () {
      var nextTheme = root.dataset.theme === 'dark' ? 'light' : 'dark';
      renderTheme(nextTheme);
      try {
        localStorage.setItem('bukuma-theme', nextTheme);
      } catch (error) {
        // Theme still works for this page when storage is unavailable.
      }
    });
  }
}());
