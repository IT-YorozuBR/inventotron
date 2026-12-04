// Atalhos da busca: "/" ou Ctrl+K focam; setas percorrem; Enter abre; Esc fecha.
document.addEventListener("keydown", (ev) => {
  const campo = document.getElementById("q");
  if (!campo) return;
  const digitando = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") || (ev.key === "/" && !digitando)) {
    ev.preventDefault();
    campo.focus();
    campo.select();
    return;
  }
  const painel = document.getElementById("resultados");
  if (!painel) return;
  const links = [...painel.querySelectorAll("a.resultado")];
  const atual = links.indexOf(document.activeElement);
  if (document.activeElement !== campo && atual < 0) return;
  if (ev.key === "ArrowDown" && links.length) {
    ev.preventDefault();
    links[Math.min(atual + 1, links.length - 1)].focus();
  } else if (ev.key === "ArrowUp" && atual >= 0) {
    ev.preventDefault();
    (atual === 0 ? campo : links[atual - 1]).focus();
  } else if (ev.key === "Escape") {
    campo.value = "";
    painel.innerHTML = "";
    campo.focus();
  }
});

// Filtro das listas de opções nos formulários (sem diferenciar acentos).
const simples = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
document.addEventListener("input", (ev) => {
  const alvo = ev.target.dataset && ev.target.dataset.filtra;
  if (!alvo) return;
  const termo = simples(ev.target.value);
  document.querySelectorAll(`#${alvo} label`).forEach((l) => {
    l.hidden = !simples(l.textContent).includes(termo) && !l.querySelector("input:checked");
  });
});
// Enter no filtro não envia o formulário.
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && ev.target.dataset && ev.target.dataset.filtra) ev.preventDefault();
});

// Fecha o painel flutuante ao clicar fora.
document.addEventListener("click", (ev) => {
  const painel = document.querySelector("#resultados.flutuante");
  if (painel && !ev.target.closest(".busca-topo")) painel.innerHTML = "";
});
