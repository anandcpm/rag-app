const routes = {
  web: ["A signed-in browser posts a question to /answer. FastAPI calls RAGService and returns an HTML fragment with numbered citations.", "How does equity vest over five years?"],
  api: ["A client sends JSON with its session cookie and X-RAG-Request header. The same service returns an answer and a list of sources as JSON.", 'POST /ask  {"question":"How does equity vest?","top_k":4}'],
  mcp: ["ChatGPT sends an OAuth bearer token to /mcp. The tool calls RAGService and returns the answer with filenames cited in the text.", 'ask_faq({"question":"How does equity vest?"})'],
  list: ["The MCP tool reads the shared file registry directly. It returns filenames without embedding a query or calling the chat model.", "list_faq({})"]
};
const buttons = document.querySelectorAll("[data-route]");
for (const button of buttons) {
  button.addEventListener("click", () => {
    const route = button.dataset.route;
    for (const item of buttons) item.setAttribute("aria-pressed", item === button);
    for (const node of document.querySelectorAll(".node")) {
      node.classList.toggle("active", route === "list" ? node.matches(".registry,.disk") : !node.matches(".registry"));
    }
    document.querySelector("#route-title").textContent = button.querySelector("strong").textContent;
    document.querySelector("#route-detail").textContent = routes[route][0];
    document.querySelector("#example").textContent = routes[route][1];
  });
}

const passages = [
  ["Equity vesting", "faq_employee.md", 0.92],
  ["Annual equity review", "faq_employee.md", 0.68],
  ["Password reset", "faq_auth.md", 0.22],
  ["SSO setup", "faq_sso.md", 0.11]
];
const slider = document.querySelector("#limit");
function rank() {
  const limit = Number(slider.value);
  document.querySelector("#count").textContent = limit;
  const selected = passages.slice(0, limit);
  const extra = passages.find(row => row[1] !== selected[0][1]);
  const backfill = selected.every(row => row[1] === selected[0][1]);
  if (backfill) selected.push(extra);
  const list = document.querySelector("#hits");
  list.replaceChildren();
  for (const row of passages) {
    const item = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = row[0] + " · " + row[1];
    const status = document.createElement("strong");
    status.textContent = row[2].toFixed(2) + (backfill && row === extra ? " · Added" : selected.includes(row) ? " · Selected" : " · Skipped");
    item.classList.toggle("chosen", selected.includes(row));
    item.append(label, status);
    list.append(item);
  }
  document.querySelector("#summary").textContent = backfill
    ? "Added the best passage from a second file. The model receives " + selected.length + " passages."
    : "The selected passages already cover multiple files.";
}
slider.addEventListener("input", rank);
rank();
