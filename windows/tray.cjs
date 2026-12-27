'use strict';

const { app, Menu, Tray, nativeImage } = require('electron');
const path = require('node:path');

function showWindow(win) {
  if (!win || win.isDestroyed()) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function installTray(win, name) {
  if (process.platform !== 'win32') return;
  let tray;
  const show = () => showWindow(win);
  const hide = () => { if (!win.isDestroyed()) win.hide(); };
  try {
    const icon = nativeImage.createFromPath(path.join(__dirname, 'client.ico'));
    if (icon.isEmpty()) throw new Error('Missing client.ico');
    tray = new Tray(icon);
    tray.setToolTip(name);
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: '打开' + name, click: show },
      { label: '隐藏窗口', click: hide },
      { type: 'separator' },
      { label: '退出' + name, click: () => app.quit() },
    ]));
    tray.on('click', show);
    tray.on('double-click', show);
  } catch (error) {
    if (tray && !tray.isDestroyed()) tray.destroy();
    // Without a working tray the close button must still exit the client.
    console.error(name, '系统托盘不可用', error.message);
    return;
  }

  function hideOnClose(event) {
    if (tray.isDestroyed()) return;
    event.preventDefault();
    hide();
  }
  function allowClose() {
    win.removeListener('close', hideOnClose);
  }
  function dispose() {
    app.removeListener('before-quit', allowClose);
    app.removeListener('will-quit', dispose);
    if (!tray.isDestroyed()) tray.destroy();
  }
  win.on('close', hideOnClose);
  win.once('closed', dispose);
  // Updates and explicit quits must close even when the window is hidden.
  app.once('before-quit', allowClose);
  app.once('will-quit', dispose);
}

module.exports = { installTray, showWindow };
