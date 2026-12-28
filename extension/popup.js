// Flash Download Manager (FlashDM) — Popup Controller

const BRIDGE_BASE_URL = "http://127.0.0.1:6880";
const STORAGE_TOKEN_KEY = "bridgeToken";

const statusBadge = document.getElementById("status-badge");
const tabTitleEl = document.getElementById("tab-title");
const downloadTabBtn = document.getElementById("download-tab-btn");
const customUrlInput = document.getElementById("custom-url-input");
const sendUrlBtn = document.getElementById("send-url-btn");
const bridgeTokenInput = document.getElementById("bridge-token-input");
const saveTokenBtn = document.getElementById("save-token-btn");
const tokenStatusEl = document.getElementById("token-status");
const feedbackEl = document.getElementById("feedback");

let activeTabInfo = { url: "", title: "" };

function setFeedback(text, color = "#8e8e93") {
  feedbackEl.textContent = text;
  feedbackEl.style.color = color;
}

function updateTokenStatus(hasToken) {
  if (!tokenStatusEl) {
    return;
  }
  if (hasToken) {
    tokenStatusEl.textContent = "Configured";
    tokenStatusEl.className = "token-status token-configured";
  } else {
    tokenStatusEl.textContent = "Not set";
    tokenStatusEl.className = "token-status token-missing";
  }
}

async function loadBridgeToken() {
  try {
    const stored = await chrome.storage.local.get(STORAGE_TOKEN_KEY);
    const token =
      typeof stored[STORAGE_TOKEN_KEY] === "string" ? stored[STORAGE_TOKEN_KEY].trim() : "";
    if (bridgeTokenInput) {
      bridgeTokenInput.value = token;
    }
    updateTokenStatus(Boolean(token));
    if (!token) {
      setFeedback("Paste your local bridge_token below to enable sending downloads.", "#ff9f0a");
    }
  } catch (_err) {
    updateTokenStatus(false);
  }
}

async function saveBridgeToken() {
  const token = (bridgeTokenInput ? bridgeTokenInput.value : "").trim();
  try {
    if (token) {
      await chrome.storage.local.set({ [STORAGE_TOKEN_KEY]: token });
      updateTokenStatus(true);
      setFeedback("✓ Bridge auth token saved.", "#30d158");
    } else {
      await chrome.storage.local.remove(STORAGE_TOKEN_KEY);
      updateTokenStatus(false);
      setFeedback("Bridge auth token cleared.", "#ff9f0a");
    }
  } catch (_err) {
    setFeedback("Could not save bridge auth token.", "#ff453a");
  }
}

async function checkBridgeHealth() {
  try {
    const resp = await fetch(`${BRIDGE_BASE_URL}/health`, { method: "GET" });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const data = await resp.json();
    statusBadge.textContent = `● Online (v${data.version || "3.0.0"})`;
    statusBadge.className = "status-badge status-online";
    return true;
  } catch (_err) {
    statusBadge.textContent = "○ Offline";
    statusBadge.className = "status-badge status-offline";
    return false;
  }
}

async function loadActiveTab() {
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tabs && tabs.length > 0) {
      const tab = tabs[0];
      activeTabInfo = {
        url: tab.url || "",
        title: tab.title || ""
      };
      tabTitleEl.textContent = activeTabInfo.title || activeTabInfo.url || "No active HTTP page";
    }
  } catch (_err) {
    tabTitleEl.textContent = "Unable to inspect current tab";
  }
}

function dispatchDownload(url, referrer, title) {
  if (!url || (!url.startsWith("http://") && !url.startsWith("https://"))) {
    setFeedback("Please provide a valid http:// or https:// URL.", "#ff9f0a");
    return;
  }

  setFeedback("Sending link to Flash Download Manager…", "#8e8e93");
  chrome.runtime.sendMessage(
    {
      action: "sendDownload",
      url,
      referrer,
      title
    },
    (res) => {
      if (res && res.success) {
        setFeedback("✓ Enqueued in Flash Download Manager!", "#30d158");
      } else {
        setFeedback(
          (res && res.error) || "Could not reach FlashDM on 127.0.0.1:6880.",
          "#ff453a"
        );
      }
    }
  );
}

downloadTabBtn.addEventListener("click", () => {
  dispatchDownload(activeTabInfo.url, activeTabInfo.url, activeTabInfo.title);
});

sendUrlBtn.addEventListener("click", () => {
  const customUrl = customUrlInput.value.trim();
  dispatchDownload(customUrl, activeTabInfo.url, "");
});

customUrlInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    const customUrl = customUrlInput.value.trim();
    dispatchDownload(customUrl, activeTabInfo.url, "");
  }
});

if (saveTokenBtn) {
  saveTokenBtn.addEventListener("click", saveBridgeToken);
}

if (bridgeTokenInput) {
  bridgeTokenInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      saveBridgeToken();
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  checkBridgeHealth();
  loadActiveTab();
  loadBridgeToken();
});
