// Flash Download Manager (FlashDM) — Manifest V3 Background Service Worker

const BRIDGE_BASE_URL = "http://127.0.0.1:6880";
const MENU_DOWNLOAD_LINK = "flashdm-download-link";
const MENU_DOWNLOAD_PAGE = "flashdm-download-page";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_DOWNLOAD_LINK,
      title: "Download with Flash Download Manager",
      contexts: ["link", "video", "audio"]
    });

    chrome.contextMenus.create({
      id: MENU_DOWNLOAD_PAGE,
      title: "Download Page Media with FlashDM",
      contexts: ["page"]
    });
  });
});

function showNotification(title, message) {
  chrome.notifications.create({
    type: "basic",
    iconUrl: "icons/icon128.png",
    title,
    message
  });
}

async function sendToFlashDM({ url, referrer = "", title = "" }) {
  try {
    const response = await fetch(`${BRIDGE_BASE_URL}/download`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({
        url,
        referrer,
        title
      })
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) {
      const errMsg = data.error || `HTTP ${response.status}`;
      showNotification("FlashDM Error", `Could not enqueue download: ${errMsg}`);
      return { success: false, error: errMsg };
    }

    showNotification("Flash Download Manager", data.message || "Enqueued in FlashDM");
    return { success: true, message: data.message || "Enqueued in FlashDM" };
  } catch (err) {
    const offlineMsg = "Flash Download Manager desktop app is not running on 127.0.0.1:6880.";
    showNotification("FlashDM Offline", offlineMsg);
    return { success: false, error: offlineMsg };
  }
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === MENU_DOWNLOAD_LINK) {
    const targetUrl = info.linkUrl || info.srcUrl || "";
    if (targetUrl) {
      sendToFlashDM({
        url: targetUrl,
        referrer: info.pageUrl || (tab && tab.url) || "",
        title: (tab && tab.title) || ""
      });
    }
  } else if (info.menuItemId === MENU_DOWNLOAD_PAGE) {
    const pageUrl = info.pageUrl || (tab && tab.url) || "";
    if (pageUrl) {
      sendToFlashDM({
        url: pageUrl,
        referrer: pageUrl,
        title: (tab && tab.title) || ""
      });
    }
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.action === "sendDownload") {
    sendToFlashDM({
      url: msg.url || "",
      referrer: msg.referrer || "",
      title: msg.title || ""
    }).then(sendResponse);
    return true; // keep channel open for async response
  }
  return false;
});
