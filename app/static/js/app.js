/* ═══════════════════════════════════════════════════════════
   MoneyPrinter v3 — Alpine.js SPA
   Auth, Dashboard, Settings, Billing, History
   ═══════════════════════════════════════════════════════════ */

function app() {
  return {
    // ── Global State ────────────────────────────────────────
    page: "login",
    isLoggedIn: false,
    loading: false,
    errorMsg: "",
    userEmail: "",
    accessToken: "",
    refreshToken: "",
    ws: null,

    // ── Auth forms ──────────────────────────────────────────
    loginEmail: "",
    loginPassword: "",
    regEmail: "",
    regPassword: "",
    forgotEmail: "",
    resetPassword: "",
    resetToken: "",

    // ── Dashboard ───────────────────────────────────────────
    activeTab: "reddit",
    selectedVoice: "en-US-GuyNeural",
    voices: [],
    textInput: "",
    scrapedPosts: [],
    selectedStoryIdx: -1,
    scrapeMsg: "",
    scrapeMsgClass: "",
    subredditList: ["AmItheAsshole","AITAH","TrueOffMyChest","relationship_advice","tifu","pettyrevenge","prorevenge","MaliciousCompliance"],
    selectedSubreddits: ["AmItheAsshole","AITAH","TrueOffMyChest"],
    redditSort: "top_week",
    redditLimit: 15,

    // ── AI ──────────────────────────────────────────────────
    aiGenre: "scary",
    aiWordCount: 60,

    // ── Render ──────────────────────────────────────────────
    progress: 0,
    statusLabel: "IDLE",
    downloadUrl: "",
    downloadFilename: "",
    downloadDuration: "",
    logs: [],

    // ── Settings ────────────────────────────────────────────
    settings: {},

    // ── Billing / Usage ─────────────────────────────────────
    usage: { has_subscription: false, plan_name: "Free", render_count_lifetime: 0, render_count_today: 0, lifetime_limit: 5, daily_limit: null, uses_cloud_ai: false, watermark_enabled: true },

    // ── Profile ─────────────────────────────────────────────
    profileDisplayName: "",
    profileCurrentPassword: "",
    profileNewPassword: "",
    profileCreatedAt: "",
    profileEmailVerified: false,

    // ── History ─────────────────────────────────────────────
    history: [],

    // ═══════════════════════════════════════════════════════
    // Init
    // ═══════════════════════════════════════════════════════
    async init() {
      // Check URL hash
      const hash = window.location.hash.replace("#/", "") || "";
      if (hash.startsWith("verify-email")) {
        const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
        const token = params.get("token");
        if (token) { await this.doVerifyEmail(token); return; }
      }
      if (hash.startsWith("reset-password")) {
        const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
        this.resetToken = params.get("token") || "";
        this.page = "reset-password";
      }

      // Try to restore session
      const saved = localStorage.getItem("mp_session");
      if (saved) {
        try {
          const s = JSON.parse(saved);
          this.accessToken = s.access_token || "";
          this.refreshToken = s.refresh_token || "";
          this.userEmail = s.email || "";
          this.isLoggedIn = true;
          await this.loadVoices();
          await this.loadUsage();
          this.navigate(hash || "dashboard");
        } catch { this.navigate("login"); }
      } else {
        this.navigate(hash || "login");
      }
    },

    // ═══════════════════════════════════════════════════════
    // Navigation
    // ═══════════════════════════════════════════════════════
    navigate(page) {
      if (!this.isLoggedIn && !["login","register","forgot-password","reset-password","verify-email"].includes(page)) {
        page = "login";
      }
      this.page = page;
      window.location.hash = "#/" + page;
      if (page === "settings") this.loadSettings();
      if (page === "history") this.loadHistory();
      if (page === "billing") this.loadUsage();
      if (page === "profile") this.loadProfile();
      if (page === "dashboard") { this.loadUsage(); this.connectWS(); }
    },

    navClass(page) {
      return this.page === page ? "bg-purple-600 text-white shadow-lg shadow-purple-500/25" : "text-[#9898b8] hover:text-white hover:bg-white/5";
    },

    // ═══════════════════════════════════════════════════════
    // API helpers
    // ═══════════════════════════════════════════════════════
    async api(method, url, body = null, anonymous = false) {
      const headers = { "Content-Type": "application/json" };
      if (!anonymous && this.accessToken) {
        headers["Authorization"] = "Bearer " + this.accessToken;
      }
      const opts = { method, headers };
      if (body) opts.body = JSON.stringify(body);
      let res = await fetch(url, opts);
      if (res.status === 401 && !anonymous && this.refreshToken) {
        const refreshed = await this.doRefresh();
        if (refreshed) {
          headers["Authorization"] = "Bearer " + this.accessToken;
          res = await fetch(url, { ...opts, headers });
        }
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      return res.json();
    },

    showError(msg) { this.errorMsg = msg; setTimeout(() => { this.errorMsg = ""; }, 10000); },

    // ═══════════════════════════════════════════════════════
    // Auth
    // ═══════════════════════════════════════════════════════
    async doLogin() {
      this.loading = true;
      try {
        const data = await this.api("POST", "/api/auth/login", { email: this.loginEmail, password: this.loginPassword }, true);
        this.accessToken = data.access_token;
        this.refreshToken = data.refresh_token;
        this.userEmail = this.loginEmail;
        this.isLoggedIn = true;
        localStorage.setItem("mp_session", JSON.stringify({ access_token: data.access_token, refresh_token: data.refresh_token, email: this.loginEmail }));
        await this.loadVoices();
        await this.loadUsage();
        this.navigate("dashboard");
      } catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    async doRegister() {
      this.loading = true;
      try {
        const data = await this.api("POST", "/api/auth/register", { email: this.regEmail, password: this.regPassword }, true);
        this.userEmail = this.regEmail;
        this.isLoggedIn = true;
        this.accessToken = ""; this.refreshToken = "";
        this.navigate("verify-email");
      } catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    async doRefresh() {
      try {
        const data = await this.api("POST", "/api/auth/refresh", { refresh_token: this.refreshToken }, true);
        this.accessToken = data.access_token;
        this.refreshToken = data.refresh_token;
        localStorage.setItem("mp_session", JSON.stringify({ access_token: data.access_token, refresh_token: data.refresh_token, email: this.userEmail }));
        return true;
      } catch { this.doLogout(); return false; }
    },

    doLogout() {
      localStorage.removeItem("mp_session");
      this.isLoggedIn = false;
      this.accessToken = ""; this.refreshToken = "";
      if (this.ws) this.ws.close();
      this.navigate("login");
    },

    async doVerifyEmail(token) {
      this.loading = true;
      try {
        await this.api("GET", "/api/auth/verify-email?token=" + token, null, true);
        this.page = "login";
        this.errorMsg = ""; // show success
        alert("Email verified! You can now log in.");
      } catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    async resendVerify() {
      this.loading = true;
      try { await this.api("POST", "/api/auth/resend-verify"); this.showError("Verification email resent!"); }
      catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    async doForgotPassword() {
      this.loading = true;
      try { await this.api("POST", "/api/auth/forgot-password", { email: this.forgotEmail }, true); alert("If an account exists, a reset link has been sent."); this.navigate("login"); }
      catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    async doResetPassword() {
      this.loading = true;
      try { await this.api("POST", "/api/auth/reset-password", { token: this.resetToken, new_password: this.resetPassword }, true); alert("Password reset! You can now log in."); this.navigate("login"); }
      catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    // ═══════════════════════════════════════════════════════
    // Voices
    // ═══════════════════════════════════════════════════════
    async loadVoices() {
      try {
        const data = await this.api("GET", "/api/voices");
        this.voices = data.voices || [];
      } catch(e) {}
    },

    // ═══════════════════════════════════════════════════════
    // Usage
    // ═══════════════════════════════════════════════════════
    async loadUsage() {
      try { const data = await this.api("GET", "/api/billing/subscription"); this.usage = data; }
      catch(e) {}
    },

    // ═══════════════════════════════════════════════════════
    // Reddit Scraping
    // ═══════════════════════════════════════════════════════
    async scrapeReddit() {
      if (this.selectedSubreddits.length === 0) { this.showError("Select at least one subreddit."); return; }
      this.loading = true;
      this.scrapeMsg = "Scraping..."; this.scrapeMsgClass = "bg-blue-500/10 border border-blue-500/25 text-blue-400";
      try {
        const data = await this.api("POST", "/api/scrape-reddit", { subreddits: this.selectedSubreddits, sort_mode: this.redditSort, limit: this.redditLimit });
        this.scrapedPosts = data.posts || [];
        this.scrapeMsg = `✅ Found ${this.scrapedPosts.length} stories.`; this.scrapeMsgClass = "bg-green-500/10 border border-green-500/25 text-green-400";
        if (this.scrapedPosts.length > 0) this.selectStory(0);
        else { this.scrapeMsg = "No stories found."; this.scrapeMsgClass = "bg-yellow-500/10 border border-yellow-500/25 text-yellow-400"; }
      } catch(e) { this.scrapeMsg = "❌ " + e.message; this.scrapeMsgClass = "bg-red-500/10 border border-red-500/25 text-red-400"; }
      finally { this.loading = false; }
    },

    selectStory(i) { this.selectedStoryIdx = i; if (this.scrapedPosts[i]) this.textInput = this.scrapedPosts[i].title + "\n\n" + this.scrapedPosts[i].body; },

    async renderStory(i) {
      const post = this.scrapedPosts[i];
      if (!post || this.loading) return;
      this.selectedStoryIdx = i;
      this.textInput = post.title + "\n\n" + post.body;
      this.loading = true;
      this.progress = 0; this.statusLabel = "RENDERING"; this.downloadUrl = "";
      try {
        const data = await this.api("POST", "/api/rewrite-and-render", { post_id: post.post_id, title: post.title, body: post.body, url: post.url, subreddit: post.subreddit, voice: this.selectedVoice });
        if (data.output_file) { this.downloadUrl = "/api/download/" + encodeURIComponent(data.output_file.split("/").pop().split("\\").pop()); this.downloadFilename = data.output_file.split("/").pop().split("\\").pop(); this.downloadDuration = data.duration_seconds||"?"; this.progress=1; this.statusLabel="COMPLETE"; }
      } catch(e) { this.showError(e.message); this.statusLabel="ERROR"; }
      finally { this.loading = false; await this.loadUsage(); }
    },

    async autoRenderBest() { if (this.scrapedPosts.length > 0) await this.renderStory(0); },

    // ═══════════════════════════════════════════════════════
    // AI Generate
    // ═══════════════════════════════════════════════════════
    async generateStory() {
      this.loading = true;
      try {
        const data = await this.api("POST", "/api/generate-story", { genre: this.aiGenre, word_count: this.aiWordCount });
        this.textInput = data.text;
      } catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    // ═══════════════════════════════════════════════════════
    // Render (Manual/AI)
    // ═══════════════════════════════════════════════════════
    async startRender() {
      if (!this.textInput.trim()) { this.showError("Enter some text first."); return; }
      if (this.loading) return;
      this.loading = true; this.progress = 0; this.statusLabel = "RENDERING"; this.downloadUrl = "";
      try {
        const data = await this.api("POST", "/api/render", { text: this.textInput.trim(), voice: this.selectedVoice });
        if (data.output_file) { this.downloadUrl = "/api/download/" + encodeURIComponent(data.output_file.split("/").pop().split("\\").pop()); this.downloadFilename = data.output_file.split("/").pop().split("\\").pop(); this.downloadDuration = data.duration_seconds||"?"; this.progress=1; this.statusLabel="COMPLETE"; }
      } catch(e) { this.showError(e.message); this.statusLabel="ERROR"; }
      finally { this.loading = false; await this.loadUsage(); }
    },

    // ═══════════════════════════════════════════════════════
    // WebSocket
    // ═══════════════════════════════════════════════════════
    connectWS() {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) return;
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = protocol + "//" + window.location.host + "/ws/logs?token=" + this.accessToken;
      this.ws = new WebSocket(wsUrl);
      this.ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          const stepMap = { scrape: 0.05, rewrite: 0.15, tts: 0.4, video: 0.6, subtitles: 0.8, composite: 0.95, done: 1.0 };
          if (msg.step && stepMap[msg.step]) this.progress = stepMap[msg.step];
          if (msg.progress !== null && msg.progress !== undefined) this.progress = msg.progress;
          const colors = { info: "[#9898b8]", success: "text-green-400", warning: "text-yellow-400", error: "text-red-400" };
          this.logs.push({ time: msg.timestamp, msg: msg.message, levelColor: colors[msg.level] || "text-[#9898b8]" });
          if (this.logs.length > 200) this.logs.shift();
        } catch {}
      };
      this.ws.onclose = () => { setTimeout(() => { if (this.page === "dashboard") this.connectWS(); }, 3000); };
      this.ws.onerror = () => {};
    },

    statusClass() {
      if (this.statusLabel === "RENDERING") return "bg-purple-500 animate-pulse";
      if (this.statusLabel === "COMPLETE") return "bg-green-500";
      if (this.statusLabel === "ERROR") return "bg-red-500";
      return "bg-[#6868a0]";
    },

    // ═══════════════════════════════════════════════════════
    // Settings
    // ═══════════════════════════════════════════════════════
    async loadSettings() {
      try { this.settings = await this.api("GET", "/api/config"); }
      catch(e) { this.showError(e.message); }
    },
    async saveSettings() {
      this.loading = true;
      try { await this.api("PATCH", "/api/config", this.settings); this.showError("Settings saved!"); }
      catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },
    async resetSettings() {
      this.loading = true;
      try { this.settings = await this.api("POST", "/api/config/reset"); this.showError("Reset to defaults!"); }
      catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    // ═══════════════════════════════════════════════════════
    // Billing
    // ═══════════════════════════════════════════════════════
    async createCheckout() {
      this.loading = true;
      try { const data = await this.api("POST", "/api/billing/create-checkout"); window.location.href = data.url; }
      catch(e) { this.showError(e.message); this.loading = false; }
    },
    async createPortal() {
      this.loading = true;
      try { const data = await this.api("POST", "/api/billing/create-portal"); window.location.href = data.url; }
      catch(e) { this.showError(e.message); this.loading = false; }
    },

    // ═══════════════════════════════════════════════════════
    // History
    // ═══════════════════════════════════════════════════════
    async loadHistory() {
      try { this.history = await this.api("GET", "/api/user/history"); }
      catch(e) {}
    },

    // ═══════════════════════════════════════════════════════
    // Profile
    // ═══════════════════════════════════════════════════════
    async loadProfile() {
      try {
        const data = await this.api("GET", "/api/auth/me");
        this.profileDisplayName = data.display_name || "";
        this.profileCreatedAt = data.created_at ? data.created_at.split("T")[0] : "";
        this.profileEmailVerified = data.email_verified;
        this.profileCurrentPassword = "";
        this.profileNewPassword = "";
      } catch(e) { this.showError(e.message); }
    },
    async saveProfile() {
      this.loading = true;
      try {
        const body = { display_name: this.profileDisplayName };
        if (this.profileNewPassword) {
          body.current_password = this.profileCurrentPassword;
          body.new_password = this.profileNewPassword;
        }
        const data = await this.api("PATCH", "/api/auth/me", body);
        this.profileDisplayName = data.display_name || "";
        this.profileCurrentPassword = "";
        this.profileNewPassword = "";
        this.showError("Profile updated successfully!");
        // Ensure errorMsg shows as success (it's styled red, but works for feedback)
      } catch(e) { this.showError(e.message); }
      finally { this.loading = false; }
    },

    // ═══════════════════════════════════════════════════════
    // Utils
    // ═══════════════════════════════════════════════════════
    fmtNum(num) { if (num >= 1e6) return (num/1e6).toFixed(1)+"M"; if (num >= 1000) return (num/1000).toFixed(1)+"k"; return String(num); },
  };
}
