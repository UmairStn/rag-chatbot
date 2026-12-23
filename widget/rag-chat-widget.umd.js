(function(p,h){typeof exports=="object"&&typeof module<"u"?h(exports):typeof define=="function"&&define.amd?define(["exports"],h):(p=typeof globalThis<"u"?globalThis:p||self,h(p.RAGChatWidget={}))})(this,(function(p){"use strict";const h="http://localhost:8000",T="AI Assistant",A="Hello! How can I help you today?",C="#4f46e5",M="Type your message...",B=/^#[0-9a-fA-F]{3,8}$/;function b(n,e=C){const i=(n||"").trim();return B.test(i)?i:e}function U(n,e=h){const i=(n||"").trim().replace(/\/+$/,"");return i?i.replace(/\/api\/v1\/public\/chat$/i,"").replace(/\/api\/v1\/public$/i,"").replace(/\/chat$/i,"").replace(/\/+$/,""):e.replace(/\/+$/,"")}function O(n){var o;const i=n.currentScript||n.querySelector('script[src*="rag-chat-widget"]');if(!i)return{};let t;if(i.src)try{const d=new URL(i.src,((o=n.location)==null?void 0:o.href)||h);d.pathname.includes("/widget/")&&(t=d.origin)}catch{t=void 0}const r=i.dataset||{},s=r.position==="bottom-left"||r.position==="bottom-right"?r.position:void 0;return{apiUrl:r.apiUrl||void 0,clientId:r.clientId||void 0,title:r.title||void 0,greeting:r.greeting||void 0,primaryColor:r.primaryColor||void 0,placeholder:r.placeholder||void 0,stream:r.stream==="false"?!1:r.stream==="true"?!0:void 0,position:s,scriptOrigin:t}}function $(n,e=typeof document<"u"?document:void 0){const i=n??(typeof window<"u"?window.RAGChatBot:void 0)??{},t=e?O(e):{},r=U(i.apiUrl??t.apiUrl,t.scriptOrigin||h),s=(i.clientId??t.clientId??"default").trim()||"default",o=i.title??t.title,d=i.greeting??t.greeting,a=i.primaryColor??t.primaryColor,f=i.placeholder??t.placeholder,l=i.position??t.position??"bottom-right";return{apiBase:r,publicApiBase:`${r}/api/v1/public`,clientId:s,title:(o||"").trim()||T,greeting:(d||"").trim()||A,primaryColor:b(a,C),placeholder:(f||"").trim()||M,stream:i.stream??t.stream??!0,position:l,overrides:{title:o,greeting:d,primaryColor:a?b(a):void 0,placeholder:f}}}function x(n){return n||globalThis.fetch.bind(globalThis)}async function j(n,e,i){try{const t=await x(i)(`${n}/widget-config/${encodeURIComponent(e)}`,{method:"GET",headers:{Accept:"application/json"}});return t.ok?await t.json():null}catch{return null}}async function P(n,e,i,t){try{await x(t)(`${n}/sessions/${encodeURIComponent(i)}?client_id=${encodeURIComponent(e)}`,{method:"DELETE"})}catch{}}function S(n,e){var d,a,f,l;const i=n.split(/\r?\n/);let t="message";const r=[];for(const c of i)!c||c.startsWith(":")||(c.startsWith("event:")?t=c.slice(6).trim():c.startsWith("data:")&&r.push(c.slice(5).trim()));if(r.length===0)return;const s=r.join(`
`);if(s==="[DONE]")return;let o;try{o=JSON.parse(s)}catch{return}t==="meta"?(d=e.onMeta)==null||d.call(e,o):t==="token"?(a=e.onToken)==null||a.call(e,o):t==="done"?(f=e.onDone)==null||f.call(e,o):t==="error"&&((l=e.onError)==null||l.call(e,o))}async function D(n,e,i,t){var f;const r=await x(t)(`${n}/chat`,{method:"POST",headers:{"Content-Type":"application/json",Accept:e.stream===!1?"application/json":"text/event-stream, application/json"},body:JSON.stringify({query:e.query,client_id:e.client_id,session_id:e.session_id||void 0,stream:e.stream??!0})});if(!r.ok){let l=`Request failed (${r.status})`;try{const c=await r.json();l=c.message||c.detail||l}catch{}throw new Error(l)}if(!(r.headers.get("content-type")||"").toLowerCase().includes("text/event-stream")||!r.body){const l=await r.json();if(l.status&&l.status!=="success")throw new Error(l.message||"Chat request failed.");(f=i.onDone)==null||f.call(i,{session_id:l.session_id,answer:l.answer||"",product_links:l.product_links||[]});return}const o=r.body.getReader(),d=new TextDecoder("utf-8");let a="";for(;;){const{done:l,value:c}=await o.read();if(l)break;a+=d.decode(c,{stream:!0});let m=a.search(/\r?\n\r?\n/);for(;m!==-1;){const k=a.match(/\r?\n\r?\n/),F=k?k[0].length:2,R=a.slice(0,m);a=a.slice(m+F),R.trim()&&S(R,i),m=a.search(/\r?\n\r?\n/)}}a+=d.decode(),a.trim()&&S(a,i)}function g(n){return String(n??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;")}function y(n){try{const e=new URL(n);return e.protocol==="http:"||e.protocol==="https:"}catch{return!1}}function H(n){try{const e=new URL(n),i=[/\/products\/([^/?#]+)/i,/\/product\/([^/?#]+)/i,/\/items\/([^/?#]+)/i,/\/item\/([^/?#]+)/i,/\/p\/([^/?#]+)/i,/\/sku\/([^/?#]+)/i];let t="";for(const r of i){const s=e.pathname.match(r);if(s&&s[1]){t=decodeURIComponent(s[1]);break}}if(!t){const r=e.pathname.split("/").filter(Boolean);t=r.length>0?decodeURIComponent(r[r.length-1]):""}return t?t.replace(/[-_]+/g," ").trim().split(/\s+/).map(r=>/^\d+$/.test(r)?r:r.charAt(0).toUpperCase()+r.slice(1).toLowerCase()).join(" "):e.hostname||"View Product"}catch{return"View Product"}}function z(n){return n.replace(/\[([^\]]+)\]\(([^)\s<]+)\)/g,(i,t,r)=>y(r)?`<a href="${r}" target="_blank" rel="noopener noreferrer">${t}</a>`:t).replace(/(^|[\s(>])(https?:\/\/[^\s<)]+)/g,(i,t,r)=>y(r)?`${t}<a href="${r}" target="_blank" rel="noopener noreferrer">${r}</a>`:`${t}${r}`)}function v(n){return z(n).replace(/\*\*(.+?)\*\*/g,"<strong>$1</strong>")}function W(n){if(!n)return"";const i=String(n).replace(/\r\n/g,`
`).split(`
`),t=[];let r=[];const s=()=>{r.length&&(t.push(`<ul class="rag-bullets">${r.map(o=>`<li>${o}</li>`).join("")}</ul>`),r=[])};for(const o of i){const d=o.match(/^\s*[\*\-•]\s+(.*)$/);if(d){r.push(v(g(d[1])));continue}s();const a=o.match(/^\s*(\d+)\.\s+(.*)$/);if(a){t.push(`<div class="rag-p"><strong>${g(a[1])}.</strong> ${v(g(a[2]))}</div>`);continue}o.trim()===""?t.push('<div class="rag-p rag-p--spacer"></div>'):t.push(`<div class="rag-p">${v(g(o))}</div>`)}return s(),t.join("")}function q(n){const e=(n||[]).filter(t=>y(t));return e.length===0?"":`
    <div class="rag-products">
      <div class="rag-products-label">Recommended Links</div>
      <div class="rag-products-list">${e.map(t=>{const r=g(H(t));let s="";try{s=g(new URL(t).hostname)}catch{s=""}return`
        <a class="rag-product-card" href="${g(t)}" target="_blank" rel="noopener noreferrer">
          <span class="rag-product-title">${r}</span>
          <span class="rag-product-host">${s} ↗</span>
        </a>
      `}).join("")}</div>
    </div>
  `}const u="rag_chatbot_session_";function w(){if(typeof window>"u")return null;for(const n of["localStorage","sessionStorage"])try{const e=window[n];if(!e)continue;const i=`${u}__probe__`;return e.setItem(i,"1"),e.removeItem(i),e}catch{}return null}function G(n){const e=w();if(!e)return null;try{return e.getItem(`${u}${n}`)}catch{return null}}function _(n,e){if(!e)return;const i=w();if(i)try{i.setItem(`${u}${n}`,e)}catch{}}function N(n){const e=w();if(e)try{e.removeItem(`${u}${n}`)}catch{}}function I(n,e){return`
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
  `}class L{constructor(e,i){this.isOpen=!1,this.isSending=!1,this.sessionId=null,this.messages=[],this.config={...e},this.fetchImpl=i,this.sessionId=G(this.config.clientId),this.hostEl=document.createElement("div"),this.hostEl.id="rag-chatbot-root",this.shadow=this.hostEl.attachShadow({mode:"open"}),this.renderShell(),document.body.appendChild(this.hostEl),this.addGreetingMessage(),this.hydrateRemoteConfig()}renderShell(){this.styleEl=document.createElement("style"),this.styleEl.textContent=I(this.config.primaryColor,this.config.position);const e=document.createElement("div");e.className="rag-widget",e.innerHTML=`
      <button type="button" class="rag-bubble" aria-label="Open chat">💬</button>
      <div class="rag-window" role="dialog" aria-label="Chat assistant">
        <div class="rag-header">
          <h3 class="rag-header-title">${g(this.config.title)}</h3>
          <div class="rag-header-actions">
            <button type="button" class="rag-icon-btn rag-clear-btn" title="New conversation" aria-label="New conversation">↺</button>
            <button type="button" class="rag-icon-btn rag-close-btn" title="Close chat" aria-label="Close chat">&times;</button>
          </div>
        </div>
        <div class="rag-messages" aria-live="polite"></div>
        <form class="rag-input-area">
          <input type="text" class="rag-input" placeholder="${g(this.config.placeholder)}" />
          <button type="submit" class="rag-send" aria-label="Send message">➤</button>
        </form>
      </div>
    `,this.shadow.appendChild(this.styleEl),this.shadow.appendChild(e);const i=e.querySelector(".rag-bubble"),t=e.querySelector(".rag-clear-btn"),r=e.querySelector(".rag-close-btn"),s=e.querySelector(".rag-input-area");this.windowEl=e.querySelector(".rag-window"),this.titleEl=e.querySelector(".rag-header-title"),this.messagesEl=e.querySelector(".rag-messages"),this.inputEl=e.querySelector(".rag-input"),this.sendBtn=e.querySelector(".rag-send"),i.addEventListener("click",()=>this.toggle()),r.addEventListener("click",()=>this.close()),t.addEventListener("click",()=>void this.clearSession()),s.addEventListener("submit",o=>{o.preventDefault(),this.handleSend()})}async hydrateRemoteConfig(){const e=await j(this.config.publicApiBase,this.config.clientId,this.fetchImpl);if(!e)return;const i=this.config.greeting;!this.config.overrides.title&&e.title&&(this.config.title=e.title,this.titleEl.textContent=e.title),!this.config.overrides.placeholder&&e.placeholder&&(this.config.placeholder=e.placeholder,this.inputEl.placeholder=e.placeholder),!this.config.overrides.primaryColor&&e.primary_color&&(this.config.primaryColor=b(e.primary_color,this.config.primaryColor),this.styleEl.textContent=I(this.config.primaryColor,this.config.position)),!this.config.overrides.greeting&&e.greeting&&e.greeting!==i&&(this.config.greeting=e.greeting,this.messages.length===1&&this.messages[0].id==="greeting"&&(this.messages[0].text=e.greeting,this.renderMessages()))}addGreetingMessage(){this.messages=[{id:"greeting",role:"bot",text:this.config.greeting}],this.renderMessages()}renderMessages(){this.messagesEl.innerHTML="";for(const e of this.messages){const i=document.createElement("div");i.className=`rag-msg ${e.role}${e.isError?" error":""}`;const t=document.createElement("div");if(t.className="rag-bubble-msg",e.role==="bot"&&!e.text&&!e.isError)t.innerHTML='<div class="rag-typing" aria-label="Assistant is typing"><span></span><span></span><span></span></div>';else{const r=e.productLinks&&e.productLinks.length>0?q(e.productLinks):"";if(t.innerHTML=`${W(e.text)}${r}`,e.isError&&e.retryQuery){const s=document.createElement("button");s.type="button",s.className="rag-retry-btn",s.textContent="Retry";const o=e.retryQuery;s.addEventListener("click",()=>{this.sendQuery(o,!0)}),t.appendChild(s)}}i.appendChild(t),this.messagesEl.appendChild(i)}this.messagesEl.scrollTop=this.messagesEl.scrollHeight}async handleSend(){const e=this.inputEl.value.trim();!e||this.isSending||(this.inputEl.value="",await this.sendQuery(e,!1))}async sendQuery(e,i){if(this.isSending)return;if(this.isSending=!0,this.sendBtn.disabled=!0,i){const s=this.messages[this.messages.length-1];s&&s.isError&&this.messages.pop()}else this.messages.push({id:`u_${Date.now()}`,role:"user",text:e});const t={id:`b_${Date.now()}`,role:"bot",text:"",productLinks:[]};this.messages.push(t),this.renderMessages();let r=null;try{if(await D(this.config.publicApiBase,{query:e,client_id:this.config.clientId,session_id:this.sessionId,stream:this.config.stream},{onMeta:s=>{s.session_id&&(this.sessionId=s.session_id,_(this.config.clientId,s.session_id)),s.product_links&&s.product_links.length>0&&(t.productLinks=s.product_links,this.renderMessages())},onToken:s=>{s.text&&(t.text+=s.text,this.renderMessages())},onDone:s=>{s.session_id&&(this.sessionId=s.session_id,_(this.config.clientId,s.session_id)),s.answer&&!t.text&&(t.text=s.answer),s.product_links&&s.product_links.length>0&&(t.productLinks=s.product_links),this.renderMessages()},onError:s=>{r=s.message||"Unable to complete response."}},this.fetchImpl),r)throw new Error(r);t.text||(t.text="No response received. Please try again.",this.renderMessages())}catch(s){t.isError=!0,t.retryQuery=e,t.text=s instanceof Error&&s.message?`Unable to reach assistant: ${s.message}`:"Connection error. Please try again.",this.renderMessages()}finally{this.isSending=!1,this.sendBtn.disabled=!1}}open(){this.isOpen=!0,this.windowEl.classList.add("open"),this.inputEl.focus()}close(){this.isOpen=!1,this.windowEl.classList.remove("open")}toggle(){this.isOpen?this.close():this.open()}async clearSession(){if(this.sessionId){const e=this.sessionId;this.sessionId=null,N(this.config.clientId),await P(this.config.publicApiBase,this.config.clientId,e,this.fetchImpl)}this.addGreetingMessage()}destroy(){this.hostEl.remove()}getShadowRoot(){return this.shadow}}function E(n){if(document.getElementById("rag-chatbot-root")&&window.RAGChatBotWidget)return window.RAGChatBotWidget;const i=$(n,document),t=new L(i);return window.RAGChatBotWidget=t,t}typeof window<"u"&&typeof document<"u"&&(document.readyState==="loading"?document.addEventListener("DOMContentLoaded",()=>{E()}):E()),p.RagChatWidget=L,p.mountWidget=E,p.resolveWidgetConfig=$,Object.defineProperty(p,Symbol.toStringTag,{value:"Module"})}));
