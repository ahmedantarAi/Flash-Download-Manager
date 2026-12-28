// Flash Download Manager (FlashDM) — Manifest V3 Background Service Worker

const BRIDGE_BASE_URL = "http://127.0.0.1:6880";
const BRIDGE_TOKEN_HEADER = "X-FlashDM-Token";
const STORAGE_TOKEN_KEY = "bridgeToken";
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

async function getBridgeToken() {
  try {
    const stored = await chrome.storage.local.get(STORAGE_TOKEN_KEY);
    return typeof stored[STORAGE_TOKEN_KEY] === "string"
      ? stored[STORAGE_TOKEN_KEY].trim()
      : "";
  } catch (_err) {
    return "";
  }
}

async function sendToFlashDM({ url, referrer = "", title = "" }) {
  const token = await getBridgeToken();
  if (!token) {
    const missingMsg =
      "Bridge auth token not configured. Open the FlashDM extension popup to paste your local token.";
    showNotification("FlashDM Token Required", missingMsg);
    return { success: false, error: missingMsg };
  }

  try {
    const response = await fetch(`${BRIDGE_BASE_URL}/download`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        [BRIDGE_TOKEN_HEADER]: token
      },
      body: JSON.stringify({
        url,
        referrer,
        title
      })
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) {
      let errMsg = data.error || `HTTP ${response.status}`;
      if (response.status === 401) {
        errMsg =
          "Invalid Bridge Auth Token. Copy the token from FlashDM's bridge_token file into the extension popup.";
      } else if (response.status === 403) {
        errMsg = "Bridge rejected this browser extension origin.";
      }
      showNotification("FlashDM Error", `Could not enqueue download: ${errMsg}`);
      return { success: false, error: errMsg };
    }

    showNotification("Flash Download Manager", data.message || "Enqueued in FlashDM");
    return { success: true, message: data.message || "Enqueued in FlashDM" };
  } catch (_err) {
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
