(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var SCREENS = ["welcome", "photo", "profile", "result", "tryon"];
  var ROLE_LABELS = { top: "上装", bottom: "下装", outer: "外套", shoes: "鞋", accessory: "配饰" };

  var state = {
    sessionId: null,
    photoCheck: null,
    occasion: "",
    styles: [],
    budget: "不限",
    targetItem: "",
    seasonIntent: "",
    thickness: "",
    uploading: false,
    requesting: false,
    lastPayload: null,
    recommendations: null,
    tryonOutfit: null,
    tryonTaskId: null,
    tryonPollTimer: null,
    tryonBusy: false,
    tryonSessionExpired: false
  };

  function makeEl(tag, text, className) {
    var el = document.createElement(tag);
    if (text !== undefined && text !== null) el.textContent = text;
    if (className) el.className = className;
    return el;
  }

  function fmtPrice(value) {
    var n = Number(value);
    if (!isFinite(n)) return "¥-";
    return "¥" + (Number.isInteger(n) ? String(n) : n.toFixed(2));
  }

  /* ---------- 屏幕切换与步骤条 ---------- */
  function showScreen(name) {
    if (name !== "tryon") stopTryonPoll();
    SCREENS.forEach(function (s) {
      $("screen-" + s).classList.toggle("hidden", s !== name);
    });
    window.scrollTo(0, 0);
    updateSteps(name);
    if (name === "profile") updateProfileNote();
  }

  function updateSteps(screen) {
    var map = { welcome: 0, photo: 1, profile: 2, result: 3, tryon: 4 };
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

  function clearSession() {
    state.sessionId = null;
    state.photoCheck = null;
    try { sessionStorage.removeItem("fitmirror_session"); } catch (e) { /* ignore */ }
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
    clearSession();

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
    $("btnSubmitProfile").disabled = !(hOk && wOk && !!state.occasion && budgetOk) || state.requesting;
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

  bindSingleChoice("targetChips", function (value) { state.targetItem = value; });
  bindSingleChoice("seasonChips", function (value) { state.seasonIntent = value; });
  bindSingleChoice("thicknessChips", function (value) { state.thickness = value; });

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

  /* ---------- 推荐请求与结果渲染 ---------- */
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
      notes: $("inputNotes").value.trim(),
      target_item: state.targetItem || null,
      season_intent: state.seasonIntent || null,
      thickness: state.thickness || null
    };
  }

  function setRequesting(flag) {
    state.requesting = flag;
    $("btnMoreOutfits").disabled = flag;
    $("btnMoreOutfits").textContent = flag ? "换一批中…" : "换一批";
    $("btnRetryRecommend").disabled = flag;
    updateProfileUI();
  }

  function renderResultProfile(data) {
    var box = $("resultProfile");
    box.replaceChildren();
    var p = data.profile || {};
    box.appendChild(makeEl("div", p.summary, "profile-summary"));
    var ctxParts = [];
    if (p.season_intent) ctxParts.push("季节意向：" + p.season_intent);
    else ctxParts.push("当前季节：" + (p.season || "—") + " · 店铺地区：" + (p.region || "—"));
    if (p.target_item) ctxParts.push("想买：" + p.target_item);
    if (p.thickness) ctxParts.push(p.thickness);
    if (ctxParts.length) box.appendChild(makeEl("div", ctxParts.join(" · "), "size-note"));
    var sa = data.size_advice || {};
    var sizeText = "建议尺码：上装 " + (sa.top_size || "—") + " · 下装 " + (sa.bottom_size || "—");
    box.appendChild(makeEl("div", sizeText, "size-advice"));
    (sa.notes || []).forEach(function (note) {
      box.appendChild(makeEl("div", note, "size-note"));
    });
    if (!state.sessionId) {
      box.appendChild(makeEl("div", "未上传全身照：本次推荐仅依据身高体重；生成上身效果图前需要先补一张全身照。", "size-note"));
    }
  }

  function buildItemRow(item) {
    var row = makeEl("div", "", "outfit-item");
    var thumb;
    if (item.image_url) {
      thumb = document.createElement("img");
      thumb.className = "item-thumb";
      thumb.alt = item.name;
      thumb.loading = "lazy";
      thumb.src = item.image_url;
      thumb.addEventListener("error", function () {
        var placeholder = makeEl("div", "无图", "item-thumb item-thumb-empty");
        if (thumb.parentNode) thumb.parentNode.replaceChild(placeholder, thumb);
      });
    } else {
      thumb = makeEl("div", "无图", "item-thumb item-thumb-empty");
    }
    row.appendChild(thumb);

    var info = makeEl("div", "", "item-info");
    info.appendChild(makeEl("span", item.name, "item-name"));
    var roleLabel = ROLE_LABELS[item.role] || item.role;
    info.appendChild(makeEl("span", roleLabel + " · " + item.color + " · " + item.recommended_size + " 码", "item-meta"));
    if (item.reason) info.appendChild(makeEl("div", item.reason, "item-reason"));
    row.appendChild(info);

    row.appendChild(makeEl("div", fmtPrice(item.price), "item-price"));
    return row;
  }

  /* ---------- AI 试穿 ---------- */
  function stopTryonPoll() {
    if (state.tryonPollTimer) {
      clearTimeout(state.tryonPollTimer);
      state.tryonPollTimer = null;
    }
    state.tryonTaskId = null;
  }

  function showTryonLoading(text) {
    $("tryonError").classList.add("hidden");
    $("tryonResult").classList.add("hidden");
    $("tryonLoading").classList.remove("hidden");
    $("tryonStage").textContent = text || "AI 正在为你换上这套搭配…";
  }

  function showTryonError(message, sessionExpired, canRetry) {
    stopTryonPoll();
    state.tryonSessionExpired = !!sessionExpired;
    $("tryonLoading").classList.add("hidden");
    $("tryonResult").classList.add("hidden");
    $("tryonError").classList.remove("hidden");
    $("tryonErrorMsg").textContent = message || "AI 试衣生成失败，请稍后重试";
    $("btnTryonRetry").textContent = sessionExpired ? "重新上传全身照" : "重新生成";
    $("btnTryonRetry").classList.toggle("hidden", canRetry === false);
    window.scrollTo(0, 0);
  }

  function renderTryonOutfitInfo(outfit) {
    var box = $("tryonResultOutfit");
    box.replaceChildren();
    box.appendChild(makeEl("div", outfit.name, "tryon-outfit-name"));
    var parts = outfit.items.map(function (item) {
      var roleLabel = ROLE_LABELS[item.role] || item.role;
      return item.name + "（" + roleLabel + " · " + item.recommended_size + " 码）";
    });
    box.appendChild(makeEl("div", parts.join(" + "), "tryon-outfit-items"));
    box.appendChild(makeEl("div", "整套 " + fmtPrice(outfit.price_total), "tryon-outfit-total"));
  }

  function showTryonResult(resultUrl, outfit) {
    stopTryonPoll();
    $("tryonLoading").classList.add("hidden");
    $("tryonError").classList.add("hidden");
    $("tryonResult").classList.remove("hidden");
    $("tryonResultImg").src = resultUrl;
    var save = $("btnTryonSave");
    save.href = resultUrl;
    save.setAttribute("download", "fitmirror-tryon-" + outfit.outfit_id + ".jpg");
    renderTryonOutfitInfo(outfit);
    window.scrollTo(0, 0);
  }

  function pollTryonTask(taskId, outfit, failures) {
    state.tryonPollTimer = setTimeout(async function () {
      if (state.tryonTaskId !== taskId) return;
      try {
        var data = await api("/api/tryon/tasks/" + encodeURIComponent(taskId));
        if (state.tryonTaskId !== taskId) return;
        if (data.status === "succeeded" && data.result_url) {
          showTryonResult(data.result_url, outfit);
          return;
        }
        if (data.status === "failed") {
          var message = (data.error && data.error.message) || "AI 试衣生成失败，请稍后重试";
          var expired = !!(data.error && data.error.code === "SESSION_NOT_FOUND");
          if (expired) clearSession();
          showTryonError(message, expired);
          return;
        }
        showTryonLoading(data.stage_text || "AI 正在为你换上这套搭配…");
        pollTryonTask(taskId, outfit, 0);
      } catch (err) {
        if (failures >= 2) {
          showTryonError("网络异常，请检查网络后重试", false);
          return;
        }
        pollTryonTask(taskId, outfit, failures + 1);
      }
    }, 2000);
  }

  async function handleTryon(outfit) {
    if (!outfit || !outfit.tryon_supported || state.tryonBusy) return;
    if (!state.sessionId) {
      showToast("生成上身效果需要先上传一张全身照");
      showScreen("photo");
      return;
    }
    state.tryonBusy = true;
    state.tryonOutfit = outfit;
    state.tryonSessionExpired = false;
    stopTryonPoll();
    showScreen("tryon");
    showTryonLoading("正在提交试衣任务…");
    try {
      var data = await api("/api/tryon", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId, outfit_id: outfit.outfit_id })
      });
      state.tryonTaskId = data.task_id;
      if (data.status === "succeeded" && data.result_url) {
        showTryonResult(data.result_url, outfit);
        return;
      }
      pollTryonTask(data.task_id, outfit, 0);
    } catch (err) {
      if (err.code === "SESSION_NOT_FOUND" || err.code === "SESSION_PHOTO_REQUIRED") {
        clearSession();
        showTryonError(err.message || "全身照会话已过期，请重新上传全身照后再试", true);
      } else if (err.code === "SESSION_TRYON_LIMIT_REACHED" || err.code === "DAILY_LIMIT_REACHED") {
        showTryonError(err.message || "试衣次数已达上限", false, false);
      } else {
        showTryonError(err.message || "提交试衣任务失败，请稍后重试", false);
      }
    } finally {
      state.tryonBusy = false;
    }
  }

  $("btnTryonCancel").addEventListener("click", function () { showScreen("result"); });
  $("btnTryonBackFromError").addEventListener("click", function () { showScreen("result"); });
  $("btnTryonOther").addEventListener("click", function () { showScreen("result"); });
  $("btnTryonRetry").addEventListener("click", function () {
    if (state.tryonSessionExpired) {
      showScreen("photo");
      return;
    }
    handleTryon(state.tryonOutfit);
  });

  function buildOutfitCard(outfit) {
    var card = makeEl("article", "", "outfit-card");

    var head = makeEl("div", "", "outfit-head");
    head.appendChild(makeEl("span", outfit.style, "outfit-style"));
    head.appendChild(makeEl("h3", outfit.name, "outfit-name"));
    card.appendChild(head);

    var itemsBox = makeEl("div", "", "outfit-items");
    outfit.items.forEach(function (item) { itemsBox.appendChild(buildItemRow(item)); });
    card.appendChild(itemsBox);

    var total = makeEl("div", "", "outfit-total");
    total.appendChild(makeEl("span", "整套合计"));
    total.appendChild(makeEl("b", fmtPrice(outfit.price_total)));
    card.appendChild(total);

    if (outfit.reason) {
      var reasonBox = makeEl("div", "", "outfit-reason");
      reasonBox.appendChild(makeEl("span", "推荐理由", "outfit-reason-label"));
      reasonBox.appendChild(document.createTextNode(outfit.reason));
      card.appendChild(reasonBox);
    }

    if (outfit.tips && outfit.tips.length) {
      var tips = makeEl("ul", "", "outfit-tips");
      outfit.tips.forEach(function (tip) { tips.appendChild(makeEl("li", tip)); });
      card.appendChild(tips);
    }

    var foot = makeEl("div", "", "outfit-foot");
    var btn = makeEl("button", outfit.tryon_supported ? "生成上身效果" : "暂不支持 AI 试穿", "btn primary");
    btn.type = "button";
    btn.disabled = !outfit.tryon_supported;
    btn.addEventListener("click", function () { handleTryon(outfit); });
    foot.appendChild(btn);
    if (!outfit.tryon_supported && outfit.tryon_unsupported_reason) {
      foot.appendChild(makeEl("div", outfit.tryon_unsupported_reason, "tryon-reason"));
    } else if (!state.sessionId) {
      foot.appendChild(makeEl("div", "未上传全身照：点击后会先去上传一张全身照", "tryon-reason"));
    }
    card.appendChild(foot);
    return card;
  }

  function renderRecommendations(data) {
    renderResultProfile(data);
    var list = $("resultOutfits");
    list.replaceChildren();
    (data.outfits || []).forEach(function (outfit) { list.appendChild(buildOutfitCard(outfit)); });
  }

  async function requestRecommendations(excludeOutfitIds, allowSessionRetry) {
    if (state.requesting) return;
    var payload = state.lastPayload || buildPayload();
    state.lastPayload = payload;
    var body = {
      session_id: payload.session_id,
      height_cm: payload.height_cm,
      weight_kg: payload.weight_kg,
      occasion: payload.occasion,
      style_preference: payload.style_preference,
      budget: payload.budget,
      notes: payload.notes,
      target_item: payload.target_item || null,
      season_intent: payload.season_intent || null,
      thickness: payload.thickness || null,
      exclude_outfit_ids: excludeOutfitIds || []
    };

    setRequesting(true);
    showScreen("result");
    $("resultLoading").classList.remove("hidden");
    $("resultError").classList.add("hidden");
    $("resultBody").classList.add("hidden");

    var retryWithoutSession = false;
    try {
      var data = await api("/api/recommendations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      state.recommendations = data;
      state.lastExclude = excludeOutfitIds || [];
      renderRecommendations(data);
      $("resultBody").classList.remove("hidden");
    } catch (err) {
      if (err.code === "SESSION_NOT_FOUND" && body.session_id && allowSessionRetry !== false) {
        // 服务重启或会话过期导致本地照片会话失效：清掉会话，自动按「未上传照片」重试一次
        clearSession();
        state.lastPayload.session_id = null;
        showToast("全身照会话已过期，已按「未上传照片」为你重新推荐");
        retryWithoutSession = true;
      } else {
        $("resultErrorMsg").textContent = err.message || "请稍后重试";
        $("resultError").classList.remove("hidden");
      }
    } finally {
      $("resultLoading").classList.add("hidden");
      setRequesting(false);
    }
    if (retryWithoutSession) {
      await requestRecommendations(excludeOutfitIds, false);
    }
  }

  $("btnSubmitProfile").addEventListener("click", function () {
    var payload = buildPayload();
    state.lastPayload = payload;
    try { sessionStorage.setItem("fitmirror_payload", JSON.stringify(payload)); } catch (e) { /* ignore */ }
    requestRecommendations([]);
  });

  $("btnRetryRecommend").addEventListener("click", function () {
    requestRecommendations(state.lastExclude || []);
  });

  $("btnErrorBack").addEventListener("click", function () { showScreen("profile"); });
  $("btnEditProfile").addEventListener("click", function () { showScreen("profile"); });

  $("btnMoreOutfits").addEventListener("click", function () {
    var current = state.recommendations;
    if (!current || state.requesting) return;
    var exclude = current.outfits.map(function (outfit) {
      return outfit.items.map(function (item) { return item.product_id; }).sort().join("+");
    });
    requestRecommendations(exclude);
  });

  /* ---------- 初始化 ---------- */
  (function init() {
    try {
      var saved = JSON.parse(sessionStorage.getItem("fitmirror_session") || "null");
      var notExpired = saved && (!saved.expires_at || new Date(saved.expires_at) > new Date());
      if (notExpired && saved.session_id) {
        state.sessionId = saved.session_id;
      } else if (saved) {
        sessionStorage.removeItem("fitmirror_session");
      }
    } catch (e) { /* ignore */ }
    showScreen("welcome");
    updateProfileUI();
  })();
})();
