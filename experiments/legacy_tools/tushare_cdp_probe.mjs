const targetUrl = process.argv[2] || "https://tushare.pro/document/2?doc_id=18";
const tabs = await (await fetch("http://127.0.0.1:9222/json")).json();
const page = tabs.find((tab) => tab.type === "page");

if (!page) {
  throw new Error("No Chrome page target found on port 9222.");
}

const ws = new WebSocket(page.webSocketDebuggerUrl);
let nextId = 0;

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timeout = setTimeout(() => {
      ws.removeEventListener("message", onMessage);
      reject(new Error(`Timed out waiting for ${method}`));
    }, 15000);

    function onMessage(event) {
      const message = JSON.parse(event.data);
      if (message.id !== id) return;
      clearTimeout(timeout);
      ws.removeEventListener("message", onMessage);
      resolve(message);
    }

    ws.addEventListener("message", onMessage);
    ws.send(JSON.stringify({ id, method, params }));
  });
}

function waitForOpen() {
  return new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, { once: true });
    ws.addEventListener("error", reject, { once: true });
  });
}

await waitForOpen();
await send("Page.enable");
await send("Runtime.enable");
await send("Network.enable");

const jsonResponses = [];
ws.addEventListener("message", async (event) => {
  const message = JSON.parse(event.data);
  if (message.method !== "Network.responseReceived") return;

  const { response, requestId } = message.params;
  const contentType = response.headers["content-type"] || response.headers["Content-Type"] || "";
  const looksUseful = /json|doc|document|api/i.test(`${contentType} ${response.url}`);
  if (!looksUseful) return;

  try {
    const body = await send("Network.getResponseBody", { requestId });
    jsonResponses.push({
      url: response.url,
      status: response.status,
      contentType,
      body: body.body.slice(0, 4000),
    });
  } catch {
    // Some responses are not available by the time this probe asks for them.
  }
});

await send("Page.navigate", { url: targetUrl });
await new Promise((resolve) => setTimeout(resolve, 8000));

const expression = `JSON.stringify({
  url: location.href,
  title: document.title,
  treeCount: window.jQuery && jQuery("#jstree").jstree(true) ? jQuery("#jstree").jstree(true).get_json("#", { flat: true }).length : null,
  treeSample: window.jQuery && jQuery("#jstree").jstree(true) ? jQuery("#jstree").jstree(true).get_json("#", { flat: true }).slice(0, 30).map((node) => ({
    id: node.id,
    text: node.text,
    href: node.a_attr && node.a_attr.href,
    parent: node.parent
  })) : [],
  text: document.body.innerText.slice(0, 5000),
  html: document.body.innerHTML.slice(0, 3000),
  links: [...document.querySelectorAll("a")].slice(0, 80).map((a) => ({
    text: a.innerText.trim(),
    href: a.href
  }))
})`;

const evaluated = await send("Runtime.evaluate", {
  expression,
  returnByValue: true,
});

console.log(JSON.stringify({
  page: JSON.parse(evaluated.result.result.value),
  jsonResponses,
}, null, 2));

ws.close();
