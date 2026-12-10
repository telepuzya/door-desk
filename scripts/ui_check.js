const { JSDOM } = require("jsdom");
const base = process.argv[2] || "http://127.0.0.1:8000";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const dom = await JSDOM.fromURL(base + "/", {
    runScripts: "dangerously", resources: "usable", pretendToBeVisual: true,
    beforeParse(window) {
      window.fetch = (u, o) => fetch(new URL(u, base), o);
      window.confirm = () => true;
      Object.defineProperty(window.navigator, "clipboard", { value: { writeText: async () => {} } });
    },
  });
  const w = dom.window, d = w.document;
  const $ = (id) => d.getElementById(id);
  await sleep(800);
  const out = [];
  out.push("channels: " + $("channel").options.length);
  out.push("counter: " + $("counter").textContent);
  out.push("mock hint: " + /підставний/.test($("empty").textContent));
  $("send").click();
  await sleep(200);
  out.push("empty error: " + $("text-error").textContent + " invalid=" + $("text").getAttribute("aria-invalid"));
  $("text").value = "Добрий день, потрібні 4 білі міжкімнатні двері 800 мм, ліві, до 20 тис, Київ <img src=x onerror=alert(1)>";
  $("send").click();
  await sleep(150);
  out.push("busy: send disabled=" + $("send").disabled + " cancel hidden=" + $("cancel").classList.contains("hidden"));
  await sleep(2000);
  out.push("hash: " + w.location.hash);
  out.push("table rows: " + d.querySelectorAll("#out table tr").length);
  out.push("badges: " + [...d.querySelectorAll("#out .badge")].map((b) => b.textContent).join(" | "));
  const reply = $("reply");
  out.push("reply: " + (reply ? reply.value.slice(0, 80) : "MISSING"));
  out.push("img/script nodes in result: " + d.querySelectorAll("#out img, #out script").length);
  out.push("price: " + /Ціна/.test($("out").textContent) + ", total 23940: " + /23940/.test($("out").textContent));
  out.push("history items: " + d.querySelectorAll("#hist-list button").length);
  out.push("buttons: " + [...d.querySelectorAll("#out button")].map((b) => b.textContent).join(" | "));
  reply.value = reply.value + " Дякуємо за звернення.";
  [...d.querySelectorAll("#out button")].find((b) => b.textContent === "Зберегти правку").click();
  await sleep(500);
  out.push("after save: " + /моя правка/.test($("out").textContent) + " area has edit: " + /Дякуємо за звернення/.test($("reply").value));
  [...d.querySelectorAll("#out button")].find((b) => b.textContent === "Інший варіант").click();
  await sleep(600);
  out.push("variant buttons after regenerate: " + d.querySelectorAll("#out button[aria-label^='Варіант']").length);
  [...d.querySelectorAll("#out button")].find((b) => b.textContent.startsWith("Підтвердити")).click();
  await sleep(600);
  out.push("confirmed: " + /підтверджено/.test($("out").textContent) + " readonly=" + $("reply").readOnly);
  $("text").value = "x".repeat(1600);
  $("text").dispatchEvent(new w.Event("input"));
  await sleep(50);
  out.push("too long: " + $("text-error").textContent);
  console.log(out.join("\n"));
  w.close();
  process.exit(0);
})().catch((e) => { console.error("FAIL", e); process.exit(1); });
