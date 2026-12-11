"""Monta as linhas da lista: resultados da busca e telas de detalhe (o mesmo conteúdo das telas do site)."""
from .dados import data_br, trechos
from .lista import Linha

LIMITE_POR_GRUPO = 100
CAMINHO_NO_SITE = {"pessoa": "/pessoas/{}/", "maquina": "/maquinas/{}/", "setor": "/setores/{}/"}


def _juntar(*partes):
    return " · ".join(str(p) for p in partes if p)


def status_maquina(indice, mid, status=None):
    """(texto, chave de cor, ponto) do status de rede gravado pelo monitor do servidor."""
    st = status or indice.status.get(mid)
    if not st:
        return "Ainda não verificada", "suave", "?"
    verificado = data_br(st.get("ultima_verificacao"))
    if st["online"] is True:
        return _juntar(f"Online ({st['metodo']})" if st.get("metodo") else "Online",
                       f"verificado {verificado}" if verificado else ""), "ok", "on"
    if st["online"] is False:
        return _juntar("Offline", f"última vez online {data_br(st.get('ultima_online')) or 'nunca'}",
                       f"verificado {verificado}" if verificado else ""), "ruim", "off"
    return _juntar("Não verificável", st.get("detalhe")), "suave", "?"


# ----- linhas de entidades (usadas na busca e nos detalhes) -----

def linha_pessoa(indice, pk, termos=(), extra=""):
    p = indice.pessoas[pk]
    maquinas = [indice.maquinas[m]["hostname"] for m in indice.maquinas_da_pessoa.get(pk, [])]
    sub = _juntar(extra, p["matricula"] or ("conta genérica" if p["generica"] else "sem matrícula"),
                  indice.nome_setor(p["setor"]), p["cargo"], "" if p["ativo"] else "inativo")
    return Linha("item", p["nome"], sub, ", ".join(maquinas[:3]) + ("…" if len(maquinas) > 3 else ""),
                 trechos(p["nome"], termos), trechos(sub, termos), destino=("pessoa", pk), apagado=not p["ativo"])


def linha_maquina(indice, pk, termos=(), extra=""):
    m = indice.maquinas[pk]
    usuarios = [indice.pessoas[p]["nome"] for p in indice.pessoas_da_maquina.get(pk, [])]
    sub = _juntar(extra, m["tipo"], " ".join(x for x in (m["marca"], m["modelo"]) if x), m["ip"],
                  indice.nome_setor(m["setor"]), "" if m["ativo"] else "inativa")
    return Linha("item", m["hostname"], sub, ", ".join(usuarios[:2]) + ("…" if len(usuarios) > 2 else ""),
                 trechos(m["hostname"], termos), trechos(sub, termos), destino=("maquina", pk),
                 ponto=status_maquina(indice, pk)[2], apagado=not m["ativo"])


def linha_setor(indice, pk, termos=()):
    s = indice.setores[pk]
    sub = f"{len(indice.pessoas_do_setor.get(pk, []))} pessoas · {len(indice.maquinas_do_setor.get(pk, []))} máquinas"
    return Linha("item", s["nome"], sub, "", trechos(s["nome"], termos), destino=("setor", pk))


def linha_manutencao(indice, pk, termos=()):
    m = indice.manutencoes[pk]
    titulo = indice.titulo("manutencao", pk)
    sub = _juntar(data_br(m["data"]), m["tipo"], m["categoria"], m["descricao"])
    destino = ("maquina", m["maquina"]) if m["maquina"] in indice.maquinas else None
    return Linha("item" if destino else "info", titulo, sub, "", trechos(titulo, termos), trechos(sub, termos),
                 destino=destino)


# ----- resultados -----

_CAMPO_TITULO = {"Nome", "Nome da máquina"}


def linhas_resultados(indice, grupos, termos):
    linhas = []
    for tipo, titulo, resultados in grupos:
        linhas.append(Linha("cabecalho", titulo, direita=str(len(resultados))))
        for r in resultados[:LIMITE_POR_GRUPO]:
            pk = r.registro.id
            # Mostra o campo que deu match quando ele não está no título (ex.: "IP: 10.0.0.7").
            extra = "" if r.rotulo in _CAMPO_TITULO or tipo in ("setor", "manutencao") else f"{r.rotulo}: {r.valor}"
            if tipo == "pessoa":
                linha = linha_pessoa(indice, pk, termos, extra)
            elif tipo == "maquina":
                linha = linha_maquina(indice, pk, termos, extra)
            elif tipo == "setor":
                linha = linha_setor(indice, pk, termos)
            else:
                linha = linha_manutencao(indice, pk, termos)
            if r.aproximado:
                linha.direita = _juntar("parecido", linha.direita)
            linhas.append(linha)
        if len(resultados) > LIMITE_POR_GRUPO:
            linhas.append(Linha("aviso", f"Mais {len(resultados) - LIMITE_POR_GRUPO}: refine a busca.",
                                cor="suave"))
    return linhas


def linhas_recentes(indice, recentes):
    linhas = [Linha("cabecalho", "Abertos recentemente")]
    for tipo, pk in recentes:
        if indice.existe(tipo, pk):
            linhas.append({"pessoa": linha_pessoa, "maquina": linha_maquina, "setor": linha_setor}[tipo](indice, pk))
    return linhas if len(linhas) > 1 else []


# ----- detalhes -----

def _campo(rotulo, valor, copiar=True, destino=None, cor=None):
    valor = "" if valor is None else str(valor)
    return Linha("campo", rotulo, valor, copiar=valor if copiar and valor else None, destino=destino,
                 cor=cor or ("cor" if destino else None))


def _campos(*itens):
    return [c for c in itens if c.subtitulo]


def _historico(extra, erro, mostrar):
    """Seção de histórico de uso (vem do detalhe carregado do servidor)."""
    if extra is None:
        return [Linha("aviso", erro or "Carregando do servidor…", cor="ruim" if erro else "suave")]
    linhas = []
    for h in extra.get("historico_uso", []):
        periodo = ("antes de " if h["inicio_desconhecido"] else "") + data_br(h["inicio"])[:10]
        periodo += " → " + (data_br(h["fim"])[:10] if h["fim"] else "atual")
        if mostrar == "pessoa":
            destino = ("pessoa", h["pessoa"]) if h["pessoa"] else None
            titulo = h["pessoa_nome"] + ("" if h["pessoa"] else " (excluída)")
        else:
            destino = ("maquina", h["maquina"])
            titulo = h["hostname"]
        linhas.append(Linha("item" if destino else "info", titulo, _juntar(periodo, h["registro"]),
                            "atual" if not h["fim"] else (h.get("maquina_descricao", "") if mostrar == "maquina"
                                                          else ""), destino=destino))
    return linhas or [Linha("aviso", "Sem histórico registrado.", cor="suave")]


def detalhe(indice, tipo, pk, extra=None, erro=""):
    """(título, selos, linhas, valor principal para copiar) da tela de detalhe."""
    if tipo == "pessoa":
        return _pessoa(indice, pk, extra, erro)
    if tipo == "maquina":
        return _maquina(indice, pk, extra, erro)
    return _setor(indice, pk)


def _pessoa(indice, pk, extra, erro):
    p = indice.pessoas[pk]
    selos = (["conta genérica"] if p["generica"] else []) + ([] if p["ativo"] else ["não encontrada na última importação"])
    setor = p["setor"] if p["setor"] in indice.setores else None
    linhas = _campos(
        _campo("Matrícula", p["matricula"]),
        _campo("Setor", indice.nome_setor(setor), copiar=False, destino=("setor", setor) if setor else None),
        _campo("Cargo", p["cargo"]),
        _campo("E-mail", p["email"]),
        _campo("Login", p["login"]),
        _campo("Matrícula na planilha", p["matricula_planilha"]),
        _campo("E-mail na planilha", (extra or {}).get("email_planilha")),
        _campo("Observações", p["observacoes"]),
        _campo("Origem", _juntar(extra["origem"], "atualizado em " + data_br(extra["atualizado_em"]))
               if extra else "", copiar=False),
    )
    for a in (extra or {}).get("apelidos", []):
        linhas.append(_campo("Na planilha como", f"“{a['nome']}”: {a['status'].lower()}", copiar=False))
    maquinas = indice.maquinas_da_pessoa.get(pk, [])
    linhas.append(Linha("cabecalho", "Máquinas", direita=str(len(maquinas))))
    linhas += [linha_maquina(indice, m) for m in maquinas] or [Linha("aviso", "Nenhuma máquina vinculada.",
                                                                     cor="suave")]
    linhas.append(Linha("cabecalho", "Máquinas que já usou"))
    linhas += _historico(extra, erro, "maquina")
    return p["nome"], selos, linhas, p["matricula"] or p["nome"]


def _maquina(indice, pk, extra, erro):
    m = indice.maquinas[pk]
    status = (extra or {}).get("status")
    texto, cor, _ = status_maquina(indice, pk, status)
    selos = [] if m["ativo"] else ["não encontrada na última importação"]
    st = status or indice.status.get(pk) or {}
    linhas = []
    if st.get("ip_divergente"):
        linhas.append(Linha("aviso", f"IP cadastrado ({m['ip']}) difere do IP no DNS ({st.get('ip_resolvido')})."))
    if (status or {}).get("desatualizado"):
        linhas.append(Linha("aviso", "Última verificação antiga: o serviço monitor do servidor pode estar parado."))
    setor = m["setor"] if m["setor"] in indice.setores else None
    memoria = f"{m['memoria_gb']} GB" if m["memoria_gb"] else ""
    # Identificação e quem usa primeiro (o que mais se procura); o resto dos dados depois.
    linhas += _campos(
        _campo("Status na rede", texto, copiar=False, cor=cor),
        _campo("Nome da máquina", m["hostname"]),
        _campo("IP cadastrado", m["ip"]),
        _campo("IP resolvido (DNS)", st.get("ip_resolvido") if st.get("ip_resolvido") != m["ip"] else ""),
        _campo("Patrimônio", m["patrimonio"]),
        _campo("Número de série", m["numero_serie"]),
        _campo("Endereço MAC", m["mac"]),
        _campo("Setor", indice.nome_setor(setor), copiar=False, destino=("setor", setor) if setor else None),
    )
    usuarios = indice.pessoas_da_maquina.get(pk, [])
    linhas.append(Linha("cabecalho", "Usuários", direita=str(len(usuarios))))
    for p in usuarios:
        outras = [indice.maquinas[o]["hostname"] for o in indice.maquinas_da_pessoa.get(p, []) if o != pk]
        linha = linha_pessoa(indice, p)
        if outras:
            linha.subtitulo = _juntar(linha.subtitulo, "também usa " + ", ".join(outras))
        linhas.append(linha)
    if not usuarios:
        linhas.append(Linha("aviso", "Nenhum usuário vinculado.", cor="suave"))
    linhas.append(Linha("cabecalho", "Dados"))
    linhas += _campos(
        _campo("Tipo", m["tipo"]),
        _campo("Marca / modelo", " ".join(x for x in (m["marca"], m["modelo"]) if x)),
        _campo("Memória", memoria),
        _campo("Propriedade", m["propriedade"]),
        _campo("Situação", m["situacao"]),
        _campo("Data de aquisição", data_br(m["data_aquisicao"])),
        _campo("Usuário na planilha", m["usuario_planilha"]),
        _campo("Observações", m["observacoes"]),
        _campo("Origem", _juntar(extra["origem"], "atualizado em " + data_br(extra["atualizado_em"]))
               if extra else "", copiar=False),
    )
    for chave, titulo in (("repetidos", "Mesmo número de série ou MAC"), ("homonimos", "Outras máquinas com este nome")):
        ids = [i for i in (extra or {}).get(chave, []) if i in indice.maquinas]
        if ids:
            linhas.append(Linha("cabecalho", titulo, direita=str(len(ids))))
            linhas += [linha_maquina(indice, i) for i in ids]
    linhas.append(Linha("cabecalho", "Histórico de usuários"))
    linhas += _historico(extra, erro, "pessoa")
    manutencoes = indice.manutencoes_da_maquina.get(pk, [])
    if manutencoes:
        linhas.append(Linha("cabecalho", "Manutenções", direita=str(len(manutencoes))))
        for i in manutencoes:
            mt = indice.manutencoes[i]
            linhas.append(Linha("info", _juntar(data_br(mt["data"]) or "sem data", mt["tipo"], mt["categoria"]),
                                mt["descricao"]))
    eventos = (extra or {}).get("eventos", [])
    if eventos:
        linhas.append(Linha("cabecalho", "Histórico de status"))
        for quando, online, metodo in eventos:
            linhas.append(Linha("info", f"{data_br(quando)} · {'online' if online else 'offline'}",
                                direita=metodo or ""))
    return m["hostname"], selos, linhas, m["hostname"]


def _setor(indice, pk):
    s = indice.setores[pk]
    pessoas = sorted(indice.pessoas_do_setor.get(pk, []), key=lambda i: indice.pessoas[i]["nome"].lower())
    maquinas = sorted(indice.maquinas_do_setor.get(pk, []), key=lambda i: indice.maquinas[i]["hostname"].lower())
    linhas = [Linha("cabecalho", "Pessoas", direita=str(len(pessoas)))]
    linhas += [linha_pessoa(indice, p) for p in pessoas] or [Linha("aviso", "Nenhuma.", cor="suave")]
    linhas.append(Linha("cabecalho", "Máquinas", direita=str(len(maquinas))))
    linhas += [linha_maquina(indice, m) for m in maquinas] or [Linha("aviso", "Nenhuma.", cor="suave")]
    return f"Setor: {s['nome']}", [], linhas, s["nome"]
