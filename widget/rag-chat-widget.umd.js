(function(g,h){typeof exports=="object"&&typeof module<"u"?h(exports):typeof define=="function"&&define.amd?define(["exports"],h):(g=typeof globalThis<"u"?globalThis:g||self,h(g.RAGChatWidget={}))})(this,(function(g){"use strict";const h="http://localhost:8000",M="AI Assistant",T="Hello! How can I help you today?",E="#1e3a8a",B="Type your message...",O=/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;function C(n,e=E){const r=(n||"").trim();if(!r)return e;const t=r.startsWith("#")?r:`#${r}`;return O.test(t)?t.toLowerCase():e}function U(n,e=h){const r=(n||"").trim().replace(/\/+$/,"");return r?r.replace(/\/api\/v1\/public\/chat$/i,"").replace(/\/api\/v1\/public$/i,"").replace(/\/chat$/i,"").replace(/\/+$/,""):e.replace(/\/+$/,"")}function j(n){var o;const r=n.currentScript||n.querySelector('script[src*="rag-chat-widget"]');if(!r)return{};let t;if(r.src)try{const c=new URL(r.src,((o=n.location)==null?void 0:o.href)||h);c.pathname.includes("/widget/")&&(t=c.origin)}catch{t=void 0}const i=r.dataset||{},s=i.position==="bottom-left"||i.position==="bottom-right"?i.position:void 0;return{apiUrl:i.apiUrl||void 0,clientId:i.clientId||void 0,title:i.title||void 0,greeting:i.greeting||void 0,primaryColor:i.primaryColor||void 0,placeholder:i.placeholder||void 0,stream:i.stream==="false"?!1:i.stream==="true"?!0:void 0,position:s,scriptOrigin:t}}function $(n,e=typeof document<"u"?document:void 0){const r=n??(typeof window<"u"?window.RAGChatBot:void 0)??{},t=e?j(e):{},i=U(r.apiUrl??t.apiUrl,t.scriptOrigin||h),s=(r.clientId??t.clientId??"default").trim()||"default",o=r.title??t.title,c=r.greeting??t.greeting,a=r.primaryColor??t.primaryColor,f=r.placeholder??t.placeholder,d=r.position??t.position??"bottom-right",l=a&&C(a,"")||void 0;return{apiBase:i,publicApiBase:`${i}/api/v1/public`,clientId:s,title:(o||"").trim()||M,greeting:(c||"").trim()||T,primaryColor:l||E,placeholder:(f||"").trim()||B,stream:r.stream??t.stream??!0,position:d,overrides:{title:o,greeting:c,primaryColor:l,placeholder:f}}}function u(n){return n||globalThis.fetch.bind(globalThis)}async function H(n,e,r){try{const t=await u(r)(`${n}/widget-config/${encodeURIComponent(e)}`,{method:"GET",cache:"no-store",headers:{Accept:"application/json"}});return t.ok?await t.json():null}catch{return null}}async function P(n,e,r,t){try{await u(t)(`${n}/sessions/${encodeURIComponent(r)}?client_id=${encodeURIComponent(e)}`,{method:"DELETE"})}catch{}}function k(n,e){var c,a,f,d;const r=n.split(/\r?\n/);let t="message";const i=[];for(const l of r)!l||l.startsWith(":")||(l.startsWith("event:")?t=l.slice(6).trim():l.startsWith("data:")&&i.push(l.slice(5).trim()));if(i.length===0)return;const s=i.join(`
`);if(s==="[DONE]")return;let o;try{o=JSON.parse(s)}catch{return}t==="meta"?(c=e.onMeta)==null||c.call(e,o):t==="token"?(a=e.onToken)==null||a.call(e,o):t==="done"?(f=e.onDone)==null||f.call(e,o):t==="error"&&((d=e.onError)==null||d.call(e,o))}async function z(n,e,r,t){var f;const i=await u(t)(`${n}/chat`,{method:"POST",headers:{"Content-Type":"application/json",Accept:e.stream===!1?"application/json":"text/event-stream, application/json"},body:JSON.stringify({query:e.query,client_id:e.client_id,session_id:e.session_id||void 0,stream:e.stream??!0})});if(!i.ok){let d=`Request failed (${i.status})`;try{const l=await i.json();d=l.message||l.detail||d}catch{}throw new Error(d)}if(!(i.headers.get("content-type")||"").toLowerCase().includes("text/event-stream")||!i.body){const d=await i.json();if(d.status&&d.status!=="success")throw new Error(d.message||"Chat request failed.");(f=r.onDone)==null||f.call(r,{session_id:d.session_id,message_id:d.message_id,answer:d.answer||"",product_links:d.product_links||[],citations:d.citations||[]});return}const o=i.body.getReader(),c=new TextDecoder("utf-8");let a="";for(;;){const{done:d,value:l}=await o.read();if(d)break;a+=c.decode(l,{stream:!0});let x=a.search(/\r?\n\r?\n/);for(;x!==-1;){const A=a.match(/\r?\n\r?\n/),Y=A?A[0].length:2,R=a.slice(0,x);a=a.slice(x+Y),R.trim()&&k(R,r),x=a.search(/\r?\n\r?\n/)}}a+=c.decode(),a.trim()&&k(a,r)}async function D(n,e,r){try{return(await u(r)(`${n}/feedback`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(e)})).ok}catch{return!1}}function p(n){return String(n??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;")}function m(n){try{const e=new URL(n);return e.protocol==="http:"||e.protocol==="https:"}catch{return!1}}function I(n){try{const e=new URL(n),r=[/\/products\/([^/?#]+)/i,/\/product\/([^/?#]+)/i,/\/items\/([^/?#]+)/i,/\/item\/([^/?#]+)/i,/\/p\/([^/?#]+)/i,/\/sku\/([^/?#]+)/i];let t="";for(const i of r){const s=e.pathname.match(i);if(s&&s[1]){t=decodeURIComponent(s[1]);break}}if(!t){const i=e.pathname.split("/").filter(Boolean);t=i.length>0?decodeURIComponent(i[i.length-1]):""}return t?t.replace(/[-_]+/g," ").trim().split(/\s+/).map(i=>/^\d+$/.test(i)?i:i.charAt(0).toUpperCase()+i.slice(1).toLowerCase()).join(" "):e.hostname||"View Product"}catch{return"View Product"}}function N(n){return n.replace(/\[([^\]]+)\]\(([^)\s<]+)\)/g,(r,t,i)=>m(i)?`<a href="${i}" target="_blank" rel="noopener noreferrer">${t}</a>`:t).replace(/(^|[\s(>])(https?:\/\/[^\s<)]+)/g,(r,t,i)=>m(i)?`${t}<a href="${i}" target="_blank" rel="noopener noreferrer">${i}</a>`:`${t}${i}`)}function y(n){return N(n).replace(/\*\*(.+?)\*\*/g,"<strong>$1</strong>")}function W(n){if(!n)return"";const r=String(n).replace(/\r\n/g,`
`).split(`
`),t=[];let i=[];const s=()=>{i.length&&(t.push(`<ul class="rag-bullets">${i.map(o=>`<li>${o}</li>`).join("")}</ul>`),i=[])};for(const o of r){const c=o.match(/^\s*[\*\-•]\s+(.*)$/);if(c){i.push(y(p(c[1])));continue}s();const a=o.match(/^\s*(\d+)\.\s+(.*)$/);if(a){t.push(`<div class="rag-p"><strong>${p(a[1])}.</strong> ${y(p(a[2]))}</div>`);continue}o.trim()===""?t.push('<div class="rag-p rag-p--spacer"></div>'):t.push(`<div class="rag-p">${y(p(o))}</div>`)}return s(),t.join("")}function F(n){const e=(n||[]).filter(t=>m(t));return e.length===0?"":`
    <div class="rag-products">
      <div class="rag-products-label">Recommended Links</div>
      <div class="rag-products-list">${e.map(t=>{const i=p(I(t));let s="";try{s=p(new URL(t).hostname)}catch{s=""}return`
        <a class="rag-product-card" href="${p(t)}" target="_blank" rel="noopener noreferrer">
          <span class="rag-product-title">${i}</span>
          <span class="rag-product-host">${s} ↗</span>
        </a>
      `}).join("")}</div>
    </div>
  `}function q(n){const e=(n||[]).filter(t=>t&&m(t.url));return e.length===0?"":`
    <div class="rag-citations">
      <span class="rag-citations-label">Sources:</span>
      ${e.map(t=>{const i=p(t.title||I(t.url));return`<a class="rag-citation-chip" href="${p(t.url)}" target="_blank" rel="noopener noreferrer">${i}</a>`}).join("")}
    </div>
  `}const b="rag_chatbot_session_";function v(){if(typeof window>"u")return null;for(const n of["localStorage","sessionStorage"])try{const e=window[n];if(!e)continue;const r=`${b}__probe__`;return e.setItem(r,"1"),e.removeItem(r),e}catch{}return null}function G(n){const e=v();if(!e)return null;try{return e.getItem(`${b}${n}`)}catch{return null}}function _(n,e){if(!e)return;const r=v();if(r)try{r.setItem(`${b}${n}`,e)}catch{}}function Q(n){const e=v();if(e)try{e.removeItem(`${b}${n}`)}catch{}}function S(n,e){return`
    :host {
      all: initial;
      --rag-primary: ${n};
      --rag-bg: #ffffff;
      --rag-surface: #f8fafc;
      --rag-border: #e2e8f0;
      --rag-text: #0f172a;
      --rag-muted: #64748b;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: var(--rag-text);
    }

    *, *::before, *::after {
      box-sizing: border-box;
    }

    .rag-widget {
      position: fixed;
      bottom: 20px;
      ${e==="bottom-left"?"left: 20px;":"right: 20px;"}
      z-index: 2147483000;
      font-family: inherit;
    }

    .rag-bubble {
      width: 56px;
      height: 56px;
      border-radius: 9999px;
      border: none;
      background: var(--rag-primary);
      color: #ffffff;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.22);
      transition: transform 0.2s ease, box-shadow 0.2s ease;
      font-size: 24px;
    }

    .rag-bubble:hover {
      transform: scale(1.06);
      box-shadow: 0 10px 28px rgba(15, 23, 42, 0.28);
    }

    .rag-window {
      position: absolute;
      bottom: 72px;
      ${e==="bottom-left"?"left: 0;":"right: 0;"}
      width: min(380px, calc(100vw - 24px));
      height: min(580px, calc(100vh - 110px));
      background: var(--rag-bg);
      border: 1px solid var(--rag-border);
      border-radius: 16px;
      display: none;
      flex-direction: column;
      overflow: hidden;
      box-shadow: 0 16px 48px rgba(15, 23, 42, 0.18);
      animation: ragSlideUp 0.22s ease;
    }

    .rag-window.open {
      display: flex;
    }

    .rag-header {
      background: var(--rag-primary);
      color: #ffffff;
      padding: 14px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }

    .rag-header-title {
      margin: 0;
      font-size: 15px;
      font-weight: 600;
      line-height: 1.3;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .rag-header-actions {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .rag-icon-btn {
      background: rgba(255, 255, 255, 0.18);
      border: none;
      color: #ffffff;
      width: 28px;
      height: 28px;
      border-radius: 6px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 15px;
      line-height: 1;
      transition: background 0.15s ease;
    }

    .rag-icon-btn:hover {
      background: rgba(255, 255, 255, 0.3);
    }

    .rag-messages {
      flex: 1;
      overflow-y: auto;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      background: var(--rag-surface);
    }

    .rag-msg {
      display: flex;
      flex-direction: column;
      max-width: 85%;
    }

    .rag-msg.user {
      align-self: flex-end;
      align-items: flex-end;
    }

    .rag-msg.bot {
      align-self: flex-start;
      align-items: flex-start;
    }

    .rag-bubble-msg {
      padding: 10px 14px;
      border-radius: 14px;
      font-size: 14px;
      line-height: 1.5;
      word-break: break-word;
    }

    .rag-msg.user .rag-bubble-msg {
      background: var(--rag-primary);
      color: #ffffff;
      border-bottom-right-radius: 4px;
    }

    .rag-msg.bot .rag-bubble-msg {
      background: #ffffff;
      color: var(--rag-text);
      border: 1px solid var(--rag-border);
      border-bottom-left-radius: 4px;
    }

    .rag-msg.error .rag-bubble-msg {
      border-color: #fecaca;
      background: #fef2f2;
      color: #991b1b;
    }

    .rag-p {
      margin: 0 0 6px 0;
    }

    .rag-p:last-child {
      margin-bottom: 0;
    }

    .rag-p--spacer {
      height: 6px;
    }

    .rag-bullets {
      margin: 6px 0;
      padding-left: 18px;
    }

    .rag-bullets li {
      margin: 3px 0;
    }

    .rag-bubble-msg a {
      color: var(--rag-primary);
      text-decoration: underline;
    }

    .rag-msg.user .rag-bubble-msg a {
      color: #ffffff;
    }

    .rag-products {
      margin-top: 8px;
      padding-top: 8px;
      border-top: 1px solid var(--rag-border);
    }

    .rag-products-label {
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--rag-muted);
      margin-bottom: 6px;
    }

    .rag-products-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }

    .rag-product-card {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 10px;
      border: 1px solid var(--rag-border);
      border-radius: 8px;
      background: var(--rag-surface);
      text-decoration: none !important;
      color: var(--rag-text) !important;
      font-size: 12px;
      transition: border-color 0.15s ease;
    }

    .rag-product-card:hover {
      border-color: var(--rag-primary);
    }

    .rag-product-title {
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .rag-product-host {
      color: var(--rag-primary);
      font-size: 11px;
      flex-shrink: 0;
    }

    .rag-retry-btn {
      margin-top: 8px;
      padding: 5px 10px;
      font-size: 12px;
      font-weight: 600;
      border-radius: 6px;
      border: 1px solid #fca5a5;
      background: #ffffff;
      color: #b91c1c;
      cursor: pointer;
    }

    .rag-retry-btn:hover {
      background: #fee2e2;
    }

    .rag-citations {
      margin-top: 8px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }

    .rag-citations-label {
      font-size: 11px;
      font-weight: 600;
      color: var(--rag-muted);
    }

    .rag-citation-chip {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 9999px;
      background: var(--rag-surface);
      border: 1px solid var(--rag-border);
      color: var(--rag-primary) !important;
      text-decoration: none !important;
      max-width: 180px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .rag-citation-chip:hover {
      border-color: var(--rag-primary);
    }

    .rag-feedback-row {
      margin-top: 6px;
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .rag-feedback-btn {
      border: 1px solid var(--rag-border);
      background: #ffffff;
      border-radius: 6px;
      padding: 2px 7px;
      font-size: 12px;
      cursor: pointer;
      color: var(--rag-muted);
      transition: all 0.15s ease;
    }

    .rag-feedback-btn:hover {
      border-color: var(--rag-primary);
      color: var(--rag-text);
    }

    .rag-feedback-btn.active {
      border-color: var(--rag-primary);
      background: var(--rag-surface);
      color: var(--rag-primary);
    }

    .rag-typing {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 4px 2px;
    }

    .rag-typing span {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--rag-muted);
      animation: ragBounce 1.2s infinite ease-in-out;
    }

    .rag-typing span:nth-child(2) {
      animation-delay: 0.15s;
    }

    .rag-typing span:nth-child(3) {
      animation-delay: 0.3s;
    }

    .rag-input-area {
      padding: 12px;
      border-top: 1px solid var(--rag-border);
      background: #ffffff;
      display: flex;
      gap: 8px;
      align-items: center;
    }

    .rag-input {
      flex: 1;
      border: 1px solid var(--rag-border);
      border-radius: 9999px;
      padding: 9px 14px;
      font-size: 14px;
      font-family: inherit;
      outline: none;
      color: var(--rag-text);
      background: #ffffff;
    }

    .rag-input:focus {
      border-color: var(--rag-primary);
    }

    .rag-send {
      background: var(--rag-primary);
      border: none;
      color: #ffffff;
      width: 38px;
      height: 38px;
      border-radius: 9999px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 15px;
      flex-shrink: 0;
      transition: opacity 0.15s ease;
    }

    .rag-send:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }

    @keyframes ragSlideUp {
      from { opacity: 0; transform: translateY(14px); }
      to { opacity: 1; transform: translateY(0); }
    }

    @keyframes ragBounce {
      0%, 80%, 100% { transform: translateY(0); opacity: 0.45; }
      40% { transform: translateY(-4px); opacity: 1; }
    }

    @media (max-width: 480px) {
      .rag-window {
        position: fixed;
        inset: 0;
        width: 100vw;
        height: 100dvh;
        max-height: 100vh;
        border-radius: 0;
        bottom: 0;
        left: 0;
        right: 0;
      }
    }
  `}class L{constructor(e,r){this.isOpen=!1,this.isSending=!1,this.sessionId=null,this.messages=[],this.config={...e},this.fetchImpl=r,this.sessionId=G(this.config.clientId),this.hostEl=document.createElement("div"),this.hostEl.id="rag-chatbot-root",this.shadow=this.hostEl.attachShadow({mode:"open"}),this.renderShell(),document.body.appendChild(this.hostEl),this.addGreetingMessage(),this.hydrateRemoteConfig()}renderShell(){this.styleEl=document.createElement("style"),this.styleEl.textContent=S(this.config.primaryColor,this.config.position);const e=document.createElement("div");e.className="rag-widget",e.innerHTML=`
      <button type="button" class="rag-bubble" aria-label="Open chat">💬</button>
      <div class="rag-window" role="dialog" aria-label="Chat assistant">
        <div class="rag-header">
          <h3 class="rag-header-title">${p(this.config.title)}</h3>
          <div class="rag-header-actions">
            <button type="button" class="rag-icon-btn rag-clear-btn" title="New conversation" aria-label="New conversation">↺</button>
            <button type="button" class="rag-icon-btn rag-close-btn" title="Close chat" aria-label="Close chat">&times;</button>
          </div>
        </div>
        <div class="rag-messages" aria-live="polite"></div>
        <form class="rag-input-area">
          <input type="text" class="rag-input" placeholder="${p(this.config.placeholder)}" />
          <button type="submit" class="rag-send" aria-label="Send message">➤</button>
        </form>
      </div>
    `,this.shadow.appendChild(this.styleEl),this.shadow.appendChild(e);const r=e.querySelector(".rag-bubble"),t=e.querySelector(".rag-clear-btn"),i=e.querySelector(".rag-close-btn"),s=e.querySelector(".rag-input-area");this.windowEl=e.querySelector(".rag-window"),this.titleEl=e.querySelector(".rag-header-title"),this.messagesEl=e.querySelector(".rag-messages"),this.inputEl=e.querySelector(".rag-input"),this.sendBtn=e.querySelector(".rag-send"),r.addEventListener("click",()=>this.toggle()),i.addEventListener("click",()=>this.close()),t.addEventListener("click",()=>void this.clearSession()),s.addEventListener("submit",o=>{o.preventDefault(),this.handleSend()})}async hydrateRemoteConfig(){const e=await H(this.config.publicApiBase,this.config.clientId,this.fetchImpl);if(!e)return;const r=this.config.greeting;!this.config.overrides.title&&e.title&&(this.config.title=e.title,this.titleEl.textContent=e.title),!this.config.overrides.placeholder&&e.placeholder&&(this.config.placeholder=e.placeholder,this.inputEl.placeholder=e.placeholder),!this.config.overrides.primaryColor&&e.primary_color&&(this.config.primaryColor=C(e.primary_color,this.config.primaryColor),this.styleEl.textContent=S(this.config.primaryColor,this.config.position)),!this.config.overrides.greeting&&e.greeting&&e.greeting!==r&&(this.config.greeting=e.greeting,this.messages.length===1&&this.messages[0].id==="greeting"&&(this.messages[0].text=e.greeting,this.renderMessages()))}addGreetingMessage(){this.messages=[{id:"greeting",role:"bot",text:this.config.greeting}],this.renderMessages()}renderMessages(){this.messagesEl.innerHTML="";for(const e of this.messages){const r=document.createElement("div");r.className=`rag-msg ${e.role}${e.isError?" error":""}`;const t=document.createElement("div");if(t.className="rag-bubble-msg",e.role==="bot"&&!e.text&&!e.isError)t.innerHTML='<div class="rag-typing" aria-label="Assistant is typing"><span></span><span></span><span></span></div>';else{const i=e.productLinks&&e.productLinks.length>0?F(e.productLinks):"",s=e.citations&&e.citations.length>0?q(e.citations):"";if(t.innerHTML=`${W(e.text)}${s}${i}`,e.role==="bot"&&!e.isError&&e.messageId&&this.sessionId){const o=document.createElement("div");o.className="rag-feedback-row";const c=document.createElement("button");c.type="button",c.className=`rag-feedback-btn${e.feedback===1?" active":""}`,c.setAttribute("aria-label","Helpful"),c.textContent="👍",c.addEventListener("click",()=>void this.handleFeedback(e,1));const a=document.createElement("button");a.type="button",a.className=`rag-feedback-btn${e.feedback===-1?" active":""}`,a.setAttribute("aria-label","Not helpful"),a.textContent="👎",a.addEventListener("click",()=>void this.handleFeedback(e,-1)),o.appendChild(c),o.appendChild(a),t.appendChild(o)}if(e.isError&&e.retryQuery){const o=document.createElement("button");o.type="button",o.className="rag-retry-btn",o.textContent="Retry";const c=e.retryQuery;o.addEventListener("click",()=>{this.sendQuery(c,!0)}),t.appendChild(o)}}r.appendChild(t),this.messagesEl.appendChild(r)}this.messagesEl.scrollTop=this.messagesEl.scrollHeight}async handleSend(){const e=this.inputEl.value.trim();!e||this.isSending||(this.inputEl.value="",await this.sendQuery(e,!1))}async sendQuery(e,r){if(this.isSending)return;if(this.isSending=!0,this.sendBtn.disabled=!0,r){const s=this.messages[this.messages.length-1];s&&s.isError&&this.messages.pop()}else this.messages.push({id:`u_${Date.now()}`,role:"user",text:e});const t={id:`b_${Date.now()}`,role:"bot",text:"",productLinks:[]};this.messages.push(t),this.renderMessages();let i=null;try{if(await z(this.config.publicApiBase,{query:e,client_id:this.config.clientId,session_id:this.sessionId,stream:this.config.stream},{onMeta:s=>{s.session_id&&(this.sessionId=s.session_id,_(this.config.clientId,s.session_id)),s.product_links&&s.product_links.length>0&&(t.productLinks=s.product_links,this.renderMessages()),s.citations&&s.citations.length>0&&(t.citations=s.citations,this.renderMessages())},onToken:s=>{s.text&&(t.text+=s.text,this.renderMessages())},onDone:s=>{s.session_id&&(this.sessionId=s.session_id,_(this.config.clientId,s.session_id)),s.message_id&&(t.messageId=s.message_id),s.answer&&!t.text&&(t.text=s.answer),s.product_links&&s.product_links.length>0&&(t.productLinks=s.product_links),s.citations&&s.citations.length>0&&(t.citations=s.citations),this.renderMessages()},onError:s=>{i=s.message||"Unable to complete response."}},this.fetchImpl),i)throw new Error(i);t.text||(t.text="No response received. Please try again.",this.renderMessages())}catch(s){t.isError=!0,t.retryQuery=e,t.text=s instanceof Error&&s.message?`Unable to reach assistant: ${s.message}`:"Connection error. Please try again.",this.renderMessages()}finally{this.isSending=!1,this.sendBtn.disabled=!1}}async handleFeedback(e,r){!e.messageId||!this.sessionId||(e.feedback=r,this.renderMessages(),await D(this.config.publicApiBase,{client_id:this.config.clientId,session_id:this.sessionId,message_id:e.messageId,rating:r},this.fetchImpl))}open(){this.isOpen=!0,this.windowEl.classList.add("open"),this.inputEl.focus()}close(){this.isOpen=!1,this.windowEl.classList.remove("open")}toggle(){this.isOpen?this.close():this.open()}async clearSession(){if(this.sessionId){const e=this.sessionId;this.sessionId=null,Q(this.config.clientId),await P(this.config.publicApiBase,this.config.clientId,e,this.fetchImpl)}this.addGreetingMessage()}destroy(){this.hostEl.remove()}getShadowRoot(){return this.shadow}}function w(n){if(document.getElementById("rag-chatbot-root")&&window.RAGChatBotWidget)return window.RAGChatBotWidget;const r=$(n,document),t=new L(r);return window.RAGChatBotWidget=t,t}typeof window<"u"&&typeof document<"u"&&(document.readyState==="loading"?document.addEventListener("DOMContentLoaded",()=>{w()}):w()),g.RagChatWidget=L,g.mountWidget=w,g.resolveWidgetConfig=$,Object.defineProperty(g,Symbol.toStringTag,{value:"Module"})}));
