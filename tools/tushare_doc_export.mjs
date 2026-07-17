import fs from "node:fs/promises";
import path from "node:path";

const args = new Map(
  process.argv.slice(2).map((arg) => {
    const [key, value = "true"] = arg.split("=");
    return [key.replace(/^--/, ""), value];
  }),
);

const outDir = path.resolve(args.get("out") || "docs/tushare-md");
const limit = args.has("limit") ? Number(args.get("limit")) : Infinity;
const delayMs = Number(args.get("delay") || 1200);
const startUrl = args.get("start") || "https://tushare.pro/document/2?doc_id=18";

function slugify(input) {
  return input
    .replace(/[\\/:*?"<>|]/g, "-")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 90) || "untitled";
}

const tabs = await (await fetch("http://127.0.0.1:9222/json")).json();
const page = tabs.find((tab) => tab.type === "page");
if (!page) throw new Error("No Chrome page target found on port 9222.");

const ws = new WebSocket(page.webSocketDebuggerUrl);
let nextId = 0;

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timeout = setTimeout(() => {
      ws.removeEventListener("message", onMessage);
      reject(new Error(`Timed out waiting for ${method}`));
    }, 20000);

    function onMessage(event) {
      const message = JSON.parse(event.data);
      if (message.id !== id) return;
      clearTimeout(timeout);
      ws.removeEventListener("message", onMessage);
      if (message.error) reject(new Error(JSON.stringify(message.error)));
      else resolve(message.result);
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

async function evaluate(expression) {
  const result = await send("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.text || "Runtime evaluation failed.");
  }
  return JSON.parse(result.result.value);
}

async function navigate(url) {
  await send("Page.navigate", { url });
  await new Promise((resolve) => setTimeout(resolve, delayMs));
}

await waitForOpen();
await send("Page.enable");
await send("Runtime.enable");
await navigate(startUrl);

const tree = await evaluate(`JSON.stringify((() => {
  const instance = window.jQuery && jQuery("#jstree").jstree(true);
  if (!instance) return [];
  return instance.get_json("#", { flat: true }).map((node) => ({
    id: node.id,
    parent: node.parent,
    text: node.text.trim(),
    href: node.a_attr && node.a_attr.href || ""
  }));
})())`);

const pages = tree
  .filter((node) => /\/document\/2\?doc_id=\d+/.test(node.href))
  .map((node) => ({
    ...node,
    url: new URL(node.href, "https://tushare.pro").href,
    docId: new URL(node.href, "https://tushare.pro").searchParams.get("doc_id"),
  }))
  .slice(0, limit);

await fs.mkdir(path.join(outDir, "pages"), { recursive: true });
await fs.writeFile(path.join(outDir, "tree.json"), JSON.stringify(tree, null, 2), "utf8");

const indexLines = [
  "# Tushare Pro 文档",
  "",
  `> Source: ${startUrl}`,
  `> Exported: ${new Date().toISOString()}`,
  "",
];

const extractExpression = `JSON.stringify((() => {
  function clean(text) {
    return (text || "").replace(/\\u00a0/g, " ").replace(/[ \\t]+\\n/g, "\\n").trim();
  }

  function esc(text) {
    return clean(text).replace(/\\|/g, "\\\\|");
  }

  function tableToMarkdown(table) {
    const rows = [...table.querySelectorAll("tr")]
      .map((tr) => [...tr.children].map((cell) => esc(cell.innerText)))
      .filter((row) => row.some(Boolean));
    if (!rows.length) return "";
    const width = Math.max(...rows.map((row) => row.length));
    const normalized = rows.map((row) => [...row, ...Array(width - row.length).fill("")]);
    const header = normalized[0];
    const separator = Array(width).fill("---");
    const body = normalized.slice(1);
    return [
      "| " + header.join(" | ") + " |",
      "| " + separator.join(" | ") + " |",
      ...body.map((row) => "| " + row.join(" | ") + " |")
    ].join("\\n");
  }

  function nodeToMarkdown(node) {
    if (node.nodeType === Node.TEXT_NODE) return clean(node.textContent);
    if (node.nodeType !== Node.ELEMENT_NODE) return "";

    const tag = node.tagName.toLowerCase();
    if (["script", "style", "nav", "footer"].includes(tag)) return "";
    if (tag === "table") return "\\n\\n" + tableToMarkdown(node) + "\\n";
    if (tag === "pre") return "\\n\\n\`\`\`\\n" + clean(node.innerText) + "\\n\`\`\`\\n";
    if (tag === "code") return "\`" + clean(node.innerText) + "\`";
    if (/h[1-6]/.test(tag)) return "\\n\\n" + "#".repeat(Number(tag[1]) + 1) + " " + clean(node.innerText) + "\\n";
    if (tag === "p") return "\\n\\n" + clean(node.innerText) + "\\n";
    if (tag === "br") return "\\n";
    if (tag === "li") return "\\n- " + clean(node.innerText);
    if (tag === "img") return "";
    if (tag === "a") {
      const text = clean(node.innerText);
      const href = node.href;
      return text && href ? "[" + text + "](" + href + ")" : text;
    }

    return [...node.childNodes].map(nodeToMarkdown).filter(Boolean).join("\\n");
  }

  const main = document.querySelector("#document .col-md-9, #document article, #document .content, #document .doc-content")
    || [...document.querySelectorAll("#document .document > *")].sort((a, b) => b.innerText.length - a.innerText.length)[0]
    || document.body;

  const title = clean(main.querySelector("h1, h2, h3")?.innerText)
    || clean(document.querySelector(".breadcrumb li:last-child, .jstree-clicked")?.innerText)
    || clean(document.title)
    || "Untitled";

  const markdown = [...main.childNodes].map(nodeToMarkdown).join("\\n")
    .replace(/\\n{3,}/g, "\\n\\n")
    .trim();

  return {
    url: location.href,
    title,
    textLength: clean(main.innerText).length,
    markdown
  };
})())`;

for (const [index, pageInfo] of pages.entries()) {
  await navigate(pageInfo.url);
  const doc = await evaluate(extractExpression);
  const fileName = `${String(index + 1).padStart(3, "0")}-${pageInfo.docId}-${slugify(pageInfo.text)}.md`;
  const relativePath = `pages/${fileName}`;
  const markdown = [
    "---",
    `title: ${JSON.stringify(pageInfo.text)}`,
    `doc_id: ${pageInfo.docId}`,
    `source: ${doc.url}`,
    `tree_parent: ${JSON.stringify(pageInfo.parent)}`,
    "---",
    "",
    `# ${pageInfo.text}`,
    "",
    doc.markdown || "_No content extracted._",
    "",
  ].join("\n");

  await fs.writeFile(path.join(outDir, relativePath), markdown, "utf8");
  indexLines.push(`${"  ".repeat(Math.max(0, depthOf(pageInfo, tree) - 1))}- [${pageInfo.text}](${relativePath.replaceAll("\\", "/")})`);
  console.log(`${index + 1}/${pages.length} ${pageInfo.docId} ${pageInfo.text} ${doc.textLength}`);
}

await fs.writeFile(path.join(outDir, "index.md"), indexLines.join("\n") + "\n", "utf8");
ws.close();

function depthOf(node, allNodes) {
  let depth = 1;
  let parent = node.parent;
  while (parent && parent !== "#") {
    depth += 1;
    parent = allNodes.find((item) => item.id === parent)?.parent;
  }
  return depth;
}
