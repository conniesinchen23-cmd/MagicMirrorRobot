const form = document.getElementById("access-form");
const codeInput = document.getElementById("access-code");
const message = document.getElementById("access-message");
const submitButton = document.getElementById("access-submit");

function setMessage(text, ready = false) {
  message.textContent = text;
  message.classList.toggle("is-ready", ready);
}

async function getStatus() {
  const response = await fetch("/api/access/status", { cache: "no-store" });
  if (!response.ok) {
    throw new Error("無法確認通行碼保護狀態。");
  }
  return response.json();
}

async function redirectWhenAlreadyAuthorized() {
  try {
    const status = await getStatus();
    if (!status.enabled || status.authorized) {
      window.location.replace("/");
      return;
    }
    setMessage("請輸入分享者提供的通行碼。", true);
  } catch (error) {
    setMessage(error.message || "無法連線到魔鏡服務。");
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const code = codeInput.value.trim();
  if (!code) {
    setMessage("請輸入通行碼。");
    codeInput.focus();
    return;
  }

  submitButton.disabled = true;
  setMessage("正在驗證通行碼…", true);
  try {
    const response = await fetch("/api/access/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code })
    });
    if (!response.ok) {
      throw new Error("通行碼不正確，請向分享者確認。"
      );
    }
    codeInput.value = "";
    window.location.replace("/");
  } catch (error) {
    setMessage(error.message || "暫時無法驗證通行碼。");
    codeInput.select();
  } finally {
    submitButton.disabled = false;
  }
});

redirectWhenAlreadyAuthorized();
