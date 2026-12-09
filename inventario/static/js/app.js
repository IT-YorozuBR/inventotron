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

// ----- estoque -----

// Campo de busca com escolha (pessoa/máquina): clicar numa opção preenche o campo oculto.
document.addEventListener("click", (ev) => {
  const opcao = ev.target.closest("[data-escolhe]");
  if (!opcao) return;
  const caixa = opcao.closest(".escolher");
  caixa.querySelector("input[type=hidden]").value = opcao.dataset.valor;
  caixa.querySelector("input[type=search]").value = opcao.dataset.texto;
  caixa.querySelector(".escolhas").innerHTML = "";
  const form = caixa.closest("form");
  // A pessoa traz o setor dela (que pode ser trocado depois).
  if (opcao.dataset.setor !== undefined && form) {
    const setor = form.querySelector("select[name=setor]");
    if (setor) setor.value = opcao.dataset.setor;
  }
  if (caixa.hasAttribute("data-envia") && form) form.submit();
});
// Digitar de novo desfaz a escolha anterior; Esc fecha a lista.
document.addEventListener("input", (ev) => {
  const caixa = ev.target.closest && ev.target.closest(".escolher");
  if (caixa && ev.target.type === "search") caixa.querySelector("input[type=hidden]").value = "";
});
document.addEventListener("keydown", (ev) => {
  const caixa = ev.target.closest && ev.target.closest(".escolher");
  if (!caixa) return;
  if (ev.key === "Escape") caixa.querySelector(".escolhas").innerHTML = "";
  if (ev.key === "Enter" && ev.target.type === "search") {
    ev.preventDefault();  // Enter escolhe a primeira opção em vez de enviar o formulário
    const primeira = caixa.querySelector("[data-escolhe]");
    if (primeira) primeira.click();
  }
});
document.addEventListener("click", (ev) => {
  document.querySelectorAll(".escolher .escolhas").forEach((lista) => {
    if (!lista.closest(".escolher").contains(ev.target)) lista.innerHTML = "";
  });
});

// Linhas de itens: adicionar (a partir de <template id="X-modelo">) e remover.
document.addEventListener("click", (ev) => {
  const botao = ev.target.closest("[data-adiciona]");
  if (botao) {
    const corpo = document.getElementById(botao.dataset.adiciona);
    corpo.append(document.getElementById(botao.dataset.adiciona + "-modelo").content.cloneNode(true));
    const nova = corpo.lastElementChild;
    ajustarLinha(nova);
    const campo = nova.querySelector("select, input");
    if (campo) campo.focus();
    return;
  }
  const remover = ev.target.closest("[data-remove]");
  if (remover) {
    const linha = remover.closest("tr");
    if (linha.parentElement.children.length > 1) linha.remove();
    else linha.querySelectorAll("input, textarea, select").forEach((c) => { c.value = ""; });
  }
});

// Entrada: item individual pede números de série; entrega: unidade individual tem quantidade 1.
function ajustarLinha(linha) {
  const item = linha.querySelector("[data-tipo-item]");
  if (item) {
    const opcao = item.selectedOptions[0];
    linha.classList.toggle("serializado", !!(opcao && opcao.hasAttribute("data-serializado")));
  }
  const escolha = linha.querySelector("[data-escolha-estoque]");
  if (escolha) {
    const quantidade = linha.querySelector("input[name=quantidade]");
    const unidade = escolha.value.startsWith("u:");
    quantidade.readOnly = unidade;
    if (unidade) quantidade.value = "1";
  }
}
document.addEventListener("change", (ev) => {
  if (ev.target.matches("[data-tipo-item], [data-escolha-estoque]")) ajustarLinha(ev.target.closest("tr"));
});
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("tr.linha-item").forEach(ajustarLinha);
});

// Filtro das linhas de uma tabela (sem diferenciar acentos).
document.addEventListener("input", (ev) => {
  const alvo = ev.target.dataset && ev.target.dataset.filtraLinhas;
  if (!alvo) return;
  const termo = simples(ev.target.value);
  document.querySelectorAll(`#${alvo} tbody tr`).forEach((tr) => {
    const preenchido = [...tr.querySelectorAll("input")].some((i) => (i.type === "checkbox" ? i.checked : i.value));
    tr.hidden = !simples(tr.textContent).includes(termo) && !preenchido;
  });
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && ev.target.dataset && ev.target.dataset.filtraLinhas) ev.preventDefault();
});
