(function () {
  "use strict";

  var COPY_TIMEOUT_MS = 1800;

  var TRANSLATIONS = {
    en: {
      pageTitle: "TeamCraft — Local-First AI Software Team Orchestrator on Herdr",
      "brand.parent": "by DiQi Tech",
      "nav.features": "Features",
      "nav.console": "Console",
      "nav.quickstart": "Quick Start",
      "nav.docs": "Docs",
      "lang.aria": "Switch language to Chinese",
      "hero.badge": "v0.3.0 Released · Apache-2.0",
      "hero.title": "Specialized AI agents, working as one delivery team.",
      "hero.subtitle":
        "Local-first, stateful multi-agent software team orchestration on Herdr. Start with one CEO agent, then spawn CTO, Developer, Designer, Tester, or Doc specialists on demand across OpenCode, Codex, Claude Code, and Antigravity — with disjoint file ownership and a live Web Operations Console.",
      "hero.ctaGithub": "View on GitHub",
      "hero.ctaQuickstart": "Quick Start",
      "hero.ctaBestPractices": "Best Practices",
      "hero.pillLocal": "Local-First · macOS & Linux",
      "hero.shotAria": "Inspect Operations Console Overview",
      "features.eyebrow": "Core Advantages",
      "features.title": "Built for real engineering teams, not toy demos.",
      "features.lead":
        "TeamCraft decouples engineering roles from CLI harnesses and enforces explicit boundaries so multiple AI agents collaborate cleanly on your codebase.",
      "features.c1.title": "Hybrid Cloud + Local Cost Savings",
      "features.c1.body":
        "Pair frontier cloud models for architecture and complex work with local models (such as OpenCode + oMLX) for routine edits and independent read-only QA. Built-in usage ledgers track local vs. cloud tokens and estimated savings.",
      "features.c2.title": "Real-Time Operations Console",
      "features.c2.body":
        "Monitor live member topology, milestones, interactive task dependency graphs (DAG), events, wakes, usage analytics, and a customizable model price catalog — all locally in Dark/Light themes and EN/ZH UI.",
      "features.c3.title": "Per-Member Context Isolation",
      "features.c3.body":
        "Every specialist runs in its own dedicated Herdr pane with only the context for its assigned task — keeping context caches compact and eliminating overflow, lossy compaction, and cross-task confusion.",
      "features.c4.title": "Collision-Free & Human-Gated Delivery",
      "features.c4.body":
        "Non-overlapping --ownership prevents concurrent edit conflicts, --read-only isolates QA verification, safe recovery checks live session facts before acting, and final integration stays human-approved.",
      "console.eyebrow": "Operations Console",
      "console.title": "Observe every token, task edge, and agent pane in real time.",
      "console.lead":
        "Bound strictly to 127.0.0.1 with local session-token protection — inspect hybrid cost savings and manage task dependencies without scrolling terminal logs.",
      "console.usageAria": "Inspect Usage and Cost Savings view",
      "console.usageTag": "Cost Analytics",
      "console.usageTitle": "Usage Ledger & Estimated Cloud Savings",
      "console.usageDesc":
        "Break down input, output, and cached tokens per member and model, configure custom model pricing, and quantify how much cloud spend your local models saved.",
      "console.depsAria": "Inspect Task Dependency Graph view",
      "console.depsTag": "Workflow DAG",
      "console.depsTitle": "Interactive Task Dependency Graph",
      "console.depsDesc":
        "Create tasks directly in the browser, wire or remove upstream depends_on edges with automatic cycle validation, and track stage completion across the whole team.",
      "qs.eyebrow": "Quick Start",
      "qs.title": "From zero to a coordinated AI team in 3 steps.",
      "qs.lead":
        "Requires macOS or Linux, Python 3.10+, Herdr (HERDR_ENV=1), and at least one supported CLI agent on PATH.",
      "qs.s1.title": "Install into your project",
      "qs.s1.desc":
        "Syncs .agents/skills/ and .claude/skills/ without touching your existing opencode.json or CLAUDE.md.",
      "qs.s2.title": "Launch the CEO inside a Herdr pane",
      "qs.s2.desc":
        "Start with a single CEO orchestrator; it spawns developers and read-only testers on demand with disjoint ownership.",
      "qs.s3.title": "Start the local Web Operations Console",
      "qs.s3.desc":
        "Open http://127.0.0.1:8765/static/index.html and paste the local token from .teamcraft/api/session-token.",
      "qs.copy": "Copy",
      "qs.copied": "Copied!",
      "footer.tagline": "Local-first, stateful AI software team orchestrator on Herdr.",
      "footer.copyright": "© 2026 DiQi Tech. Released under Apache-2.0.",
      "footer.colProject": "Project",
      "footer.github": "GitHub Repository",
      "footer.release": "Release v0.3.0",
      "footer.license": "Apache-2.0 License",
      "footer.colDocs": "Documentation",
      "footer.bpEn": "Best Practices (EN)",
      "footer.bpZh": "Best Practices (中文)",
      "footer.colEcosystem": "Ecosystem",
      "lightbox.close": "Close preview"
    },
    zh: {
      pageTitle: "团匠 TeamCraft — 基于 Herdr 的本地优先 AI 软件团队编排工具",
      "brand.parent": "DiQi Tech 出品",
      "nav.features": "核心优势",
      "nav.console": "运行台",
      "nav.quickstart": "快速上手",
      "nav.docs": "文档",
      "lang.aria": "切换语言为英文",
      "hero.badge": "v0.3.0 已发布 · Apache-2.0",
      "hero.title": "让 AI 各司其职，协作交付。",
      "hero.subtitle":
        "基于 Herdr 的本地优先、有状态 AI 软件研发团队编排工具。默认只启动一名 CEO 总工，按需组建 CTO、研发、设计、测试或文档专家，自由组合 OpenCode、Codex、Claude Code 与 Antigravity，配备非重叠文件归属与实时 Web 运行台。",
      "hero.ctaGithub": "前往 GitHub",
      "hero.ctaQuickstart": "快速上手",
      "hero.ctaBestPractices": "最佳实践",
      "hero.pillLocal": "本地优先 · macOS & Linux",
      "hero.shotAria": "查看大图：团匠运行台首页总览",
      "features.eyebrow": "核心优势",
      "features.title": "为真实软件工程交付而生，而非玩具演示。",
      "features.lead":
        "团匠将工程角色与 CLI Harness 解耦，通过清晰边界让多个 AI Agent 在同一仓库中高效协作、互不干扰。",
      "features.c1.title": "云端 + 本地混合协作，显著降本",
      "features.c1.body":
        "强云端模型负责架构规划与复杂开发，本地模型（如 OpenCode + oMLX）承担常规编码与独立只读验收。内置用量账本自动区分本地与云端 Token 并估算节省成本。",
      "features.c2.title": "全流程实时 Web 运行台",
      "features.c2.body":
        "一屏掌控实时成员协作拓扑、里程碑、交互式任务依赖图（DAG）、事件与唤醒队列、用量与成本分析以及可自定义模型单价表，支持暗/亮主题与中英双语。",
      "features.c3.title": "按成员隔离上下文，拒绝溢出串味",
      "features.c3.body":
        "每名专家在独立 Herdr pane 中运行，仅保留当前任务上下文，保持缓存精简聚焦，避免超长对话触发有损压缩失忆或跨任务理解混乱。",
      "features.c4.title": "防撞车、可安全恢复、人工把关交付",
      "features.c4.body":
        "非重叠 --ownership 杜绝并发覆盖，--read-only 保障只读独立验收，恢复前先核对实时终端与会话事实，最终合并与发布始终由人工确认。",
      "console.eyebrow": "本地运行台",
      "console.title": "每一笔 Token、任务依赖与成员状态，尽在掌握。",
      "console.lead":
        "默认仅绑定 127.0.0.1 并受本地会话令牌保护——无需翻滚终端日志，即可查看混合模型节省效果并可视化管理任务依赖。",
      "console.usageAria": "查看大图：模型用量与成本节省面板",
      "console.usageTag": "成本分析",
      "console.usageTitle": "用量账本与云端节省估算",
      "console.usageDesc":
        "按成员与模型拆分输入、输出与缓存 Token，支持自定义模型费用目录，直观量化本地模型替你省下的云端开销。",
      "console.depsAria": "查看大图：任务依赖关系图",
      "console.depsTag": "任务依赖 DAG",
      "console.depsTitle": "交互式任务依赖与阶段视图",
      "console.depsDesc":
        "直接在浏览器中新建任务、增删前置 depends_on 依赖边并自动校验环路，全局追踪团队各阶段交付进度。",
      "qs.eyebrow": "快速上手",
      "qs.title": "三步启动你的 AI 研发协作团队。",
      "qs.lead":
        "环境要求：macOS 或 Linux、Python 3.10+、Herdr（HERDR_ENV=1），以及 PATH 中至少一个受支持的 CLI Agent。",
      "qs.s1.title": "安装到目标项目",
      "qs.s1.desc":
        "自动同步 .agents/skills/ 与 .claude/skills/，严格保留你已有的 opencode.json 与自建 CLAUDE.md。",
      "qs.s2.title": "在 Herdr pane 中启动 CEO",
      "qs.s2.desc":
        "默认先启动一名 CEO 总工，由其按需拉起研发与只读测试成员并分配互不重叠的文件归属。",
      "qs.s3.title": "启动本地 Web 运行台",
      "qs.s3.desc":
        "浏览器打开 http://127.0.0.1:8765/static/index.html，粘贴 .teamcraft/api/session-token 中的本地令牌即可登录。",
      "qs.copy": "复制",
      "qs.copied": "已复制",
      "footer.tagline": "基于 Herdr 的本地优先、有状态 AI 软件团队编排工具。",
      "footer.copyright": "© 2026 DiQi Tech. 基于 Apache-2.0 协议开源。",
      "footer.colProject": "项目",
      "footer.github": "GitHub 仓库",
      "footer.release": "v0.3.0 发布说明",
      "footer.license": "Apache-2.0 许可证",
      "footer.colDocs": "文档",
      "footer.bpEn": "最佳实践（English）",
      "footer.bpZh": "最佳实践（中文）",
      "footer.colEcosystem": "生态",
      "lightbox.close": "关闭预览"
    }
  };

  var currentLang = "en";

  function applyLanguage(lang) {
    var dict = TRANSLATIONS[lang] || TRANSLATIONS.en;
    currentLang = lang === "zh" ? "zh" : "en";

    document.documentElement.setAttribute("lang", currentLang === "zh" ? "zh-CN" : "en");
    document.title = dict.pageTitle;

    var textNodes = document.querySelectorAll("[data-i18n]");
    for (var i = 0; i < textNodes.length; i += 1) {
      var el = textNodes[i];
      var key = el.getAttribute("data-i18n");
      if (key && Object.prototype.hasOwnProperty.call(dict, key)) {
        el.textContent = dict[key];
      }
    }

    var ariaNodes = document.querySelectorAll("[data-i18n-aria]");
    for (var j = 0; j < ariaNodes.length; j += 1) {
      var ariaEl = ariaNodes[j];
      var ariaKey = ariaEl.getAttribute("data-i18n-aria");
      if (ariaKey && Object.prototype.hasOwnProperty.call(dict, ariaKey)) {
        ariaEl.setAttribute("aria-label", dict[ariaKey]);
      }
    }

    var imgAttr = currentLang === "zh" ? "data-img-zh" : "data-img-en";
    var altAttr = currentLang === "zh" ? "data-alt-zh" : "data-alt-en";
    var imgs = document.querySelectorAll("[data-img-en][data-img-zh]");
    for (var k = 0; k < imgs.length; k += 1) {
      var img = imgs[k];
      var nextSrc = img.getAttribute(imgAttr);
      var nextAlt = img.getAttribute(altAttr);
      if (nextSrc) {
        img.setAttribute("src", nextSrc);
      }
      if (nextAlt) {
        img.setAttribute("alt", nextAlt);
      }
    }

    var hrefAttr = currentLang === "zh" ? "data-href-zh" : "data-href-en";
    var links = document.querySelectorAll("[data-href-en][data-href-zh]");
    for (var m = 0; m < links.length; m += 1) {
      var link = links[m];
      var nextHref = link.getAttribute(hrefAttr);
      if (nextHref) {
        link.setAttribute("href", nextHref);
      }
    }

    var enOpt = document.querySelector(".lang-en");
    var zhOpt = document.querySelector(".lang-zh");
    if (enOpt && zhOpt) {
      enOpt.classList.toggle("is-active", currentLang === "en");
      zhOpt.classList.toggle("is-active", currentLang === "zh");
    }
  }

  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try {
        var ok = document.execCommand("copy");
        document.body.removeChild(textarea);
        if (ok) {
          resolve();
        } else {
          reject(new Error("copy command failed"));
        }
      } catch (err) {
        document.body.removeChild(textarea);
        reject(err);
      }
    });
  }

  function setupCopyButtons() {
    var buttons = document.querySelectorAll(".copy-btn[data-copy-target]");
    for (var i = 0; i < buttons.length; i += 1) {
      (function (btn) {
        var timerId = null;
        btn.addEventListener("click", function () {
          var targetId = btn.getAttribute("data-copy-target");
          var codeEl = targetId ? document.getElementById(targetId) : null;
          if (!codeEl) {
            return;
          }
          var content = codeEl.textContent || "";
          copyText(content)
            .then(function () {
              var dict = TRANSLATIONS[currentLang] || TRANSLATIONS.en;
              btn.textContent = dict["qs.copied"];
              btn.classList.add("is-copied");
              if (timerId) {
                window.clearTimeout(timerId);
              }
              timerId = window.setTimeout(function () {
                var latestDict = TRANSLATIONS[currentLang] || TRANSLATIONS.en;
                btn.textContent = latestDict["qs.copy"];
                btn.classList.remove("is-copied");
                timerId = null;
              }, COPY_TIMEOUT_MS);
            })
            .catch(function () {
              // Clipboard unavailable; leave button state unchanged.
            });
        });
      })(buttons[i]);
    }
  }

  function setupLightbox() {
    var lightbox = document.getElementById("lightbox");
    var lightboxImg = document.getElementById("lightbox-img");
    var lightboxCaption = document.getElementById("lightbox-caption");
    var closeBtn = document.getElementById("lightbox-close");
    if (!lightbox || !lightboxImg || !lightboxCaption || !closeBtn) {
      return;
    }

    function openLightbox(imgEl) {
      var src = imgEl.getAttribute("src");
      var alt = imgEl.getAttribute("alt") || "";
      if (!src) {
        return;
      }
      lightboxImg.setAttribute("src", src);
      lightboxImg.setAttribute("alt", alt);
      lightboxCaption.textContent = alt;
      lightbox.classList.add("is-open");
      lightbox.setAttribute("aria-hidden", "false");
    }

    function closeLightbox() {
      lightbox.classList.remove("is-open");
      lightbox.setAttribute("aria-hidden", "true");
    }

    var triggers = document.querySelectorAll("[data-zoom-trigger]");
    for (var i = 0; i < triggers.length; i += 1) {
      triggers[i].addEventListener("click", function (event) {
        var img = event.currentTarget.querySelector("img");
        if (img) {
          openLightbox(img);
        }
      });
    }

    closeBtn.addEventListener("click", closeLightbox);
    lightbox.addEventListener("click", function (event) {
      if (event.target && event.target.getAttribute("data-lightbox-close") === "true") {
        closeLightbox();
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && lightbox.classList.contains("is-open")) {
        closeLightbox();
      }
    });
  }

  function init() {
    var langBtn = document.getElementById("lang-toggle");
    if (langBtn) {
      langBtn.addEventListener("click", function () {
        applyLanguage(currentLang === "en" ? "zh" : "en");
      });
    }
    setupCopyButtons();
    setupLightbox();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
