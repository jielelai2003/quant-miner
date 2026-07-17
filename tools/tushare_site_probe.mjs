const urls = [
  "https://tushare.pro/",
  "https://tushare.pro/weborder/",
];

for (const url of urls) {
  const response = await fetch(url);
  const text = await response.text();
  const links = [...text.matchAll(/href=["']([^"']+)["']/gi)].map((match) => match[1]);
  const scripts = [...text.matchAll(/<script[^>]+src=["']([^"']+)["']/gi)].map((match) => match[1]);

  console.log(JSON.stringify({
    url,
    status: response.status,
    finalUrl: response.url,
    contentType: response.headers.get("content-type"),
    documentLinks: links.filter((link) => /doc|document/i.test(link)),
    scripts,
  }, null, 2));
}

const home = await (await fetch("https://tushare.pro/")).text();
const candidateScripts = [...home.matchAll(/<script[^>]+src=["']([^"']+)["']/gi)]
  .map((match) => new URL(match[1], "https://tushare.pro/").href)
  .filter((url) => url.includes("/static/") || url.endsWith(".js"));

for (const scriptUrl of candidateScripts.slice(-12)) {
  const response = await fetch(scriptUrl);
  const text = await response.text();
  const hits = [...text.matchAll(/.{0,80}(?:doc|document|api|items|fields).{0,80}/gi)]
    .map((match) => match[0])
    .slice(0, 20);

  if (hits.length) {
    console.log(JSON.stringify({
      scriptUrl,
      status: response.status,
      hits,
    }, null, 2));
  }
}
