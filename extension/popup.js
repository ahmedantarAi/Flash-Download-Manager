// Flash Download Manager (FlashDM) — Popup Controller

const BRIDGE_BASE_URL = "http://127.0.0.1:6880";

const statusBadge = document.getElementById("status-badge");
const tabTitleEl = document.getElementById("tab-title");
const downloadTabBtn = document.getElementById("download-tab-btn");
const customUrlInput = document.getElementById("custom-url-input");
const sendUrlBtn = document.getElementById("send-url-btn");
const feedbackEl = document.getElementById("feedback");

let activeTabInfo = { url: "", title: "" };

function setFeedback(text, color = "#8e8e93") {
  feedbackEl.textContent = text;
  feedbackEl.style.color = color;
}

async function checkBridgeHealth() {
  try {
    const resp = await fetch(`${BRIDGE_BASE_URL}/health`, { method: "GET" });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const data = await resp.json();
    statusBadge.textContent = `● Online (v${data.version || "3.0"})`;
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

document.addEventListener("DOMContentLoaded", () => {
  checkBridgeHealth();
  loadActiveTab();
});
