(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var SCREENS = ["welcome", "photo", "profile", "pending"];

  var state = {
    sessionId: null,
    photoCheck: null,
    occasion: "",
    styles: [],
    budget: "不限",
    uploading: false
  };

  function makeEl(tag, text, className) {
    var el = document.createElement(tag);
    if (text !== undefined && text !== null) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  /* ---------- 屏幕切换与步骤条 ---------- */
  function showScreen(name) {
    SCREENS.forEach(function (s) {
      $("screen-" + s).classList.toggle("hidden", s !== name);
    });
    window.scrollTo(0, 0);
    updateSteps(name);
    if (name === "profile") updateProfileNote();
  }

  function updateSteps(screen) {
    var map = { welcome: 0, photo: 1, profile: 2, pending: 3 };
    var current = map[screen] || 0;
    var steps = $("steps");
    steps.classList.toggle("hidden", current === 0);
    steps.querySelectorAll(".step-dot").forEach(function (dot) {
      var n = Number(dot.dataset.step);
      dot.classList.toggle("active", n === current);
      dot.classList.toggle("done", n < current);
    });
  }

  /* ---------- 轻提示与请求 ---------- */
  var toastTimer = null;
  function showToast(message) {
    var toast = $("toast");
    if (!toast) {
      toast = makeEl("div", "", "toast");
      toast.id = "toast";
      document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toast.classList.add("hidden"); }, 4000);
  }

  async function api(path, options) {
    var res = await fetch(path, options);
    var data = {};
    try { data = await res.json(); } catch (e) { /* 非 JSON 响应 */ }
    if (!res.ok) {
      var msg = (data && data.error && data.error.message) || ("请求失败（" + res.status + "）");
      var err = new Error(msg);
      err.code = (data && data.error && data.error.code) || "";
      throw err;
    }
    return data;
  }

  /* ---------- 前端图片压缩（长边 ≤ 2048，输出 JPEG） ---------- */
  function loadImageElement(file) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () { URL.revokeObjectURL(url); resolve(img); };
      img.onerror = function () {
        URL.revokeObjectURL(url);
        reject(new Error("图片无法读取，请换一张 JPG / PNG 照片"));
      };
      img.src = url;
    });
  }

  async function decodeImage(file) {
    if (typeof createImageBitmap === "function") {
      try {
        return await createImageBitmap(file); // 现代浏览器会按 EXIF 方向自动摆正
      } catch (e) { /* 回退到 <img> 方式 */ }
    }
    return loadImageElement(file);
  }

  async function compressImage(file, maxSide, quality) {
    maxSide = maxSide || 2048;
    quality = quality || 0.9;
    var source = await decodeImage(file);
    var sw = source.width;
    var sh = source.height;
    var scale = Math.min(1, maxSide / Math.max(sw, sh));
    var w = Math.max(1, Math.round(sw * scale));
    var h = Math.max(1, Math.round(sh * scale));
    var canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    var ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(source, 0, 0, w, h);
    if (typeof source.close === "function") source.close();
    var blob = await new Promise(function (resolve) {
      canvas.toBlob(resolve, "image/jpeg", quality);
    });
    if (!blob) throw new Error("图片压缩失败，请换一张照片");
    return blob;
  }

  /* ---------- 欢迎页 ---------- */
  $("btnStart").addEventListener("click", function () { showScreen("photo"); });

  /* ---------- 上传照片 ---------- */
  function renderPhotoStatus(check) {
    var box = $("photoStatus");
    box.replaceChildren();
    if (!check.checked) {
      box.appendChild(makeEl("div", "照片未完成智能检查，可以直接继续。", "status-msg neutral"));
      return;
    }
    if (check.usable) {
      var okBox = makeEl("div", "", "status-box ok");
      okBox.appendChild(makeEl("div", "✓ 照片检查通过", "status-title"));
      var desc = [];
      if (check.is_full_body) desc.push("正面全身");
      if (check.single_person) desc.push("单人");
      if (check.lighting_ok) desc.push("光线良好");
      if (check.is_front_facing) desc.push("正面朝向");
      if (desc.length) okBox.appendChild(makeEl("div", desc.join(" · "), "status-desc"));
      box.appendChild(okBox);
      return;
    }
    var badBox = makeEl("div", "", "status-box bad");
    badBox.appendChild(makeEl("div", "照片暂不可用，请按提示调整后重新拍摄", "status-title"));
    var ul = document.createElement("ul");
    (check.issues || []).forEach(function (issue) { ul.appendChild(makeEl("li", issue)); });
    badBox.appendChild(ul);
    box.appendChild(badBox);
  }

  function renderPhotoActions(usable) {
    var wrap = $("photoActions");
    wrap.replaceChildren();
    wrap.classList.remove("hidden");
    if (usable) {
      var nextBtn = makeEl("button", "下一步，填写身形信息", "btn primary");
      nextBtn.type = "button";
      nextBtn.addEventListener("click", function () { showScreen("profile"); });
      wrap.appendChild(nextBtn);

      var retryBtn = makeEl("button", "重新选择照片", "btn ghost");
      retryBtn.type = "button";
      retryBtn.addEventListener("click", function () { $("photoInput").click(); });
      wrap.appendChild(retryBtn);
    } else {
      var againBtn = makeEl("button", "重新选择照片", "btn primary");
      againBtn.type = "button";
      againBtn.addEventListener("click", function () { $("photoInput").click(); });
      wrap.appendChild(againBtn);

      var skipBtn = makeEl("button", "跳过照片，直接填写身形", "btn ghost");
      skipBtn.type = "button";
      skipBtn.addEventListener("click", function () { showScreen("profile"); });
      wrap.appendChild(skipBtn);
    }
  }

  $("btnChoosePhoto").addEventListener("click", function () { $("photoInput").click(); });
  $("btnSkipPhoto").addEventListener("click", function () { showScreen("profile"); });

  $("photoInput").addEventListener("change", async function (event) {
    var file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file || state.uploading) return;

    state.uploading = true;
    state.sessionId = null;
    state.photoCheck = null;
    try { sessionStorage.removeItem("fitmirror_session"); } catch (e) { /* ignore */ }

    $("photoIdle").classList.add("hidden");
    $("photoActions").classList.add("hidden");
    $("photoPreviewWrap").classList.remove("hidden");

    var preview = $("photoPreview");
    preview.src = URL.createObjectURL(file);
    var box = $("photoStatus");
    box.replaceChildren(makeEl("div", "正在检查照片…", "status-msg neutral"));

    try {
      var blob = await compressImage(file, 2048, 0.9);
      var form = new FormData();
      form.append("file", blob, "photo.jpg");
      var data = await api("/api/sessions/photos", { method: "POST", body: form });
      state.photoCheck = data.photo_check;
      if (data.photo_check.usable) {
        state.sessionId = data.session_id;
        try {
          sessionStorage.setItem("fitmirror_session", JSON.stringify({
            session_id: data.session_id,
            expires_at: data.expires_at
          }));
        } catch (e) { /* ignore */ }
      }
      renderPhotoStatus(data.photo_check);
      renderPhotoActions(!!data.photo_check.usable);
    } catch (err) {
      box.replaceChildren(makeEl("div", "上传失败：" + err.message, "status-msg error"));
      renderPhotoActions(false);
    } finally {
      state.uploading = false;
    }
  });

  /* ---------- 身形与偏好表单 ---------- */
  function updateProfileNote() {
    $("profileNote").textContent = state.sessionId
      ? "已关联你的全身照，推荐后可直接生成上身效果图"
      : "未上传全身照：可先看搭配推荐，要生成上身效果图时再补一张全身照";
  }

  function updateProfileUI() {
    var h = Number($("inputHeight").value);
    var w = Number($("inputWeight").value);
    var hOk = Number.isFinite(h) && h >= 150 && h <= 200;
    var wOk = Number.isFinite(w) && w >= 40 && w <= 150;

    var hintText = "";
    if ($("inputHeight").value !== "" && !hOk) hintText = "身高请输入 150 ~ 200 cm 之间的数字";
    else if ($("inputWeight").value !== "" && !wOk) hintText = "体重请输入 40 ~ 150 kg 之间的数字";
    var hint = $("bodyHint");
    hint.textContent = hintText;
    hint.classList.toggle("hidden", !hintText);

    var budgetOk = true;
    if (state.budget === "custom") {
      var b = Number($("inputCustomBudget").value);
      budgetOk = Number.isFinite(b) && b >= 50 && b <= 100000;
    }
    $("btnSubmitProfile").disabled = !(hOk && wOk && !!state.occasion && budgetOk);
  }

  function bindSingleChoice(containerId, onSelect) {
    var container = $(containerId);
    container.addEventListener("click", function (event) {
      var chip = event.target.closest(".chip");
      if (!chip) return;
      container.querySelectorAll(".chip").forEach(function (c) { c.classList.remove("selected"); });
      chip.classList.add("selected");
      onSelect(chip.dataset.value);
    });
  }

  bindSingleChoice("occasionChips", function (value) {
    state.occasion = value;
    updateProfileUI();
  });

  bindSingleChoice("budgetChips", function (value) {
    state.budget = value;
    $("customBudgetWrap").classList.toggle("hidden", value !== "custom");
    updateProfileUI();
  });

  $("styleChips").addEventListener("click", function (event) {
    var chip = event.target.closest(".chip");
    if (!chip) return;
    var value = chip.dataset.value;
    var index = state.styles.indexOf(value);
    if (index >= 0) {
      state.styles.splice(index, 1);
      chip.classList.remove("selected");
    } else {
      state.styles.push(value);
      chip.classList.add("selected");
    }
  });

  ["inputHeight", "inputWeight", "inputCustomBudget"].forEach(function (id) {
    $(id).addEventListener("input", updateProfileUI);
  });

  /* ---------- 提交（M2 接入推荐接口，当前先展示已填信息） ---------- */
  function buildPayload() {
    var budget = null;
    if (state.budget !== "不限") {
      budget = Number(state.budget === "custom" ? $("inputCustomBudget").value : state.budget);
    }
    return {
      session_id: state.sessionId,
      height_cm: Number($("inputHeight").value),
      weight_kg: Number($("inputWeight").value),
      occasion: state.occasion,
      style_preference: state.styles.slice(),
      budget: budget,
      notes: $("inputNotes").value.trim()
    };
  }

  function renderPendingSummary(payload) {
    var box = $("pendingSummary");
    box.replaceChildren();
    var rows = [
      ["身高体重", payload.height_cm + " cm / " + payload.weight_kg + " kg"],
      ["场合", payload.occasion],
      ["风格偏好", payload.style_preference.length ? payload.style_preference.join("、") : "不限"],
      ["每套预算", payload.budget ? (payload.budget + " 元内") : "不限"],
      ["全身照", state.sessionId ? "已上传并通过检查" : "未上传"]
    ];
    if (payload.notes) rows.push(["备注", payload.notes]);
    rows.forEach(function (row) {
      var div = makeEl("div", "", "pending-row");
      div.appendChild(makeEl("span", row[0], "pending-k"));
      div.appendChild(makeEl("span", row[1], "pending-v"));
      box.appendChild(div);
    });
  }

  $("btnSubmitProfile").addEventListener("click", function () {
    var payload = buildPayload();
    try { sessionStorage.setItem("fitmirror_payload", JSON.stringify(payload)); } catch (e) { /* ignore */ }
    renderPendingSummary(payload);
    showScreen("pending");
  });

  $("btnBackProfile").addEventListener("click", function () { showScreen("profile"); });

  /* ---------- 初始化 ---------- */
  (function init() {
    try {
      var saved = JSON.parse(sessionStorage.getItem("fitmirror_session") || "null");
      if (saved && saved.session_id) state.sessionId = saved.session_id;
    } catch (e) { /* ignore */ }
    showScreen("welcome");
    updateProfileUI();
  })();
})();
