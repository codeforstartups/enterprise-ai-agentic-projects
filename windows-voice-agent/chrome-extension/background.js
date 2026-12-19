// Vani Bridge: connects this Chrome to the Vani app running on the same PC (127.0.0.1 only)
// and carries out its browser commands in the user's own Chrome, with their logins.
// Install it in every Chrome profile Vani should use; each profile connects separately.
//
// Reading and input go through Chrome's debugger API, so clicks and typing are real
// (trusted) input. While Vani is acting, Chrome shows "Vani Bridge started debugging
// this browser"; the bridge detaches 5 seconds after Vani stops, so the bar goes away.

const PORT = 47821;
const IDLE_DETACH_MS = 5000;

let ws = null;
let lastUse = 0;
const attached = new Set();

function connect() {
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) return;
  try {
    ws = new WebSocket(`ws://127.0.0.1:${PORT}/vani`);
  } catch (e) {
    ws = null;
    return;
  }
  ws.onopen = async () => {
    ws.send(JSON.stringify({ type: "hello", version: chrome.runtime.getManifest().version, ...(await profileInfo()) }));
    chrome.action.setBadgeText({ text: "" });
  };
  ws.onmessage = async (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.type === "pong") return;
    let reply;
    try {
      reply = { id: msg.id, ok: true, result: await handle(msg) };
    } catch (e) {
      reply = { id: msg.id, ok: false, error: String((e && e.message) || e) };
    }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(reply));
  };
  ws.onclose = () => { ws = null; };
  ws.onerror = () => {};
}

// Which Chrome profile this is: its signed-in email, plus a stable id for profiles with no account.
async function profileInfo() {
  let email = "";
  try { email = (await chrome.identity.getProfileUserInfo({ accountStatus: "ANY" })).email || ""; } catch {}
  let { vaniProfileId } = await chrome.storage.local.get("vaniProfileId");
  if (!vaniProfileId) {
    vaniProfileId = crypto.randomUUID();
    await chrome.storage.local.set({ vaniProfileId });
  }
  let focused = false;
  try { focused = (await chrome.windows.getLastFocused()).focused; } catch {}
  return { email, profileId: vaniProfileId, focused };
}

// Tell Vani when this profile's window gets focus, so it works in the Chrome you are looking at.
chrome.windows.onFocusChanged.addListener((windowId) => {
  if (ws && ws.readyState === WebSocket.OPEN)
    ws.send(JSON.stringify({ type: "focus", focused: windowId !== chrome.windows.WINDOW_ID_NONE }));
});

// Keep trying to reach Vani, and keep the service worker alive while connected.
setInterval(() => {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send('{"type":"ping"}');
  else connect();
}, 5000);
chrome.alarms.create("vani-keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();

// Detach the debugger when Vani has been idle, so the banner goes away.
setInterval(async () => {
  if (attached.size && Date.now() - lastUse > IDLE_DETACH_MS) {
    for (const tabId of [...attached]) {
      attached.delete(tabId);  // forget it first, so a command arriving now attaches again instead of failing
      try { await chrome.debugger.detach({ tabId }); } catch {}
    }
  }
}, 1000);
chrome.debugger.onDetach.addListener((src) => attached.delete(src.tabId));
chrome.tabs.onRemoved.addListener((tabId) => attached.delete(tabId));

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) throw new Error("No Chrome tab is open.");
  return tab;
}

async function attach(tabId) {
  if (attached.has(tabId)) return;
  await chrome.debugger.attach({ tabId }, "1.3");
  attached.add(tabId);
  try { await chrome.debugger.sendCommand({ tabId }, "Page.enable"); } catch {}
}

// A page dialog freezes the tab until someone answers it, so Vani would hang. Answer it at once:
// "Leave site?" and plain alerts are accepted; confirm/prompt boxes (which may delete or send) are cancelled.
chrome.debugger.onEvent.addListener((source, method, params) => {
  if (method !== "Page.javascriptDialogOpening") return;
  const accept = params.type === "beforeunload" || params.type === "alert";
  chrome.debugger.sendCommand({ tabId: source.tabId }, "Page.handleJavaScriptDialog", { accept }).catch(() => {});
});

async function handle(msg) {
  lastUse = Date.now();
  switch (msg.op) {
    case "tabs": {
      const t = await activeTab();
      const tabs = await chrome.tabs.query({ windowId: t.windowId });
      return {
        active: t.id,
        tabs: tabs.map((x) => ({ id: x.id, index: x.index, title: x.title, url: x.url, status: x.status })),
      };
    }
    case "cdp": {
      const tabId = msg.tabId ?? (await activeTab()).id;
      await attach(tabId);
      for (let i = 0; ; i++) {
        try {
          return await chrome.debugger.sendCommand({ tabId }, msg.method, msg.params || {});
        } catch (e) {
          // the debugger dropped off this tab (idle detach, page swapped renderer): attach again and retry
          const m = String((e && e.message) || e);
          if (i >= 3 || !/not attached|already attached/i.test(m)) throw e;
          attached.delete(tabId);
          await new Promise((r) => setTimeout(r, 150));
          try { await attach(tabId); } catch (e2) { if (!/already attached/i.test(String(e2.message || e2))) throw e2; attached.add(tabId); }
          lastUse = Date.now();
        }
      }
    }
    case "navigate": {
      const tabId = msg.tabId ?? (await activeTab()).id;
      await chrome.tabs.update(tabId, { url: msg.url, active: true });
      return { tabId };
    }
    case "new_tab": {
      const t = await activeTab();
      const n = await chrome.tabs.create({ url: msg.url || "chrome://newtab/", active: true, windowId: t.windowId });
      return { tabId: n.id };
    }
    case "activate": {
      const tab = await chrome.tabs.update(msg.tabId, { active: true });
      await chrome.windows.update(tab.windowId, { focused: true });
      return {};
    }
    case "back": {
      await chrome.tabs.goBack(msg.tabId ?? (await activeTab()).id);
      return {};
    }
    case "tab_info": {
      const tab = await chrome.tabs.get(msg.tabId ?? (await activeTab()).id);
      return { id: tab.id, status: tab.status, url: tab.url, title: tab.title };
    }
    case "group_tabs": {
      const groupId = await chrome.tabs.group({ tabIds: msg.tabIds });
      await chrome.tabGroups.update(groupId, { title: msg.title || "", color: msg.color || "blue", collapsed: false });
      return { groupId };
    }
    case "new_window": {
      const w = await chrome.windows.create({ url: msg.url || "chrome://newtab/", focused: true, state: "maximized" });
      return { tabId: w.tabs && w.tabs[0] ? w.tabs[0].id : null };
    }
    case "reload": {  // Vani updated the bridge: load the new version without restarting Chrome
      setTimeout(() => chrome.runtime.reload(), 100);
      return {};
    }
    case "close": {
      await chrome.tabs.remove(msg.tabIds);
      return {};
    }
    case "side_by_side": {
      const [x, y, w, h] = msg.area;
      const n = msg.tabIds.length, cw = Math.floor(w / n);
      for (let i = 0; i < n; i++) {
        const tab = await chrome.tabs.get(msg.tabIds[i]);
        const bounds = { left: x + i * cw, top: y, width: cw, height: h, state: "normal" };
        const siblings = await chrome.tabs.query({ windowId: tab.windowId });
        if (siblings.length > 1) await chrome.windows.create({ tabId: tab.id, ...bounds, focused: true });
        else await chrome.windows.update(tab.windowId, { ...bounds, focused: true });
      }
      return {};
    }
    case "focus": {
      const t = await activeTab();
      await chrome.windows.update(t.windowId, { focused: true });
      return {};
    }
  }
  throw new Error("Unknown command " + msg.op);
}
