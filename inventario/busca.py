"""Busca global sobre a tabela IndiceBusca (pg_trgm + unaccent)."""
import re

from django.db import transaction
from django.db.models import Q

from .models import Equipamento, IndiceBusca, Manutencao, Pessoa, Setor
from .normalizar import sem_acento

GRUPOS = [("pessoa", "Pessoas", Pessoa), ("equipamento", "Máquinas", Equipamento),
          ("setor", "Setores", Setor), ("manutencao", "Manutenções", Manutencao)]
LIMITE_POR_GRUPO = 20


def tipo_de(obj):
    return type(obj).__name__.lower()


def _campos(obj):
    """(campo, valor, peso, é identificador)"""
    if isinstance(obj, Pessoa):
        yield "Nome", obj.nome, 10, False
        if obj.matricula:
            yield "Matrícula", obj.matricula, 10, True
            if obj.matricula_original.upper() != obj.matricula:
                yield "Matrícula", obj.matricula_original, 8, True
            digitos = re.sub(r"\D", "", obj.matricula)
            yield "Matrícula", digitos, 8, False
            yield "Matrícula", digitos.lstrip("0"), 8, True
        yield "E-mail", obj.email, 8, True
        yield "Login", obj.login, 8, True
        for apelido in obj.apelidos.all():
            yield "Apelido na planilha", apelido.nome_planilha, 6, False
        yield "Cargo", obj.cargo, 4, False
        yield "Setor", obj.setor.nome if obj.setor else "", 3, False
        for equipamento in obj.equipamentos.all():
            yield "Máquina", equipamento.hostname, 3, False
        yield "Observações", obj.observacoes, 2, False
    elif isinstance(obj, Equipamento):
        yield "Nome da máquina", obj.hostname, 10, True
        yield "Patrimônio", obj.patrimonio, 10, True
        yield "Número de série", obj.numero_serie, 9, True
        yield "Endereço MAC", obj.mac, 8, True
        yield "Endereço MAC", obj.mac.replace(":", ""), 7, True
        yield "Endereço MAC", obj.mac.replace(":", "-"), 7, True
        yield "IP", obj.ip, 9, True
        status = getattr(obj, "status_rede", None)
        if status and status.ip_resolvido and status.ip_resolvido != obj.ip:
            yield "IP resolvido", status.ip_resolvido, 8, True
        for pessoa in obj.pessoas.all():
            yield "Usuário", pessoa.nome, 6, False
        yield "Usuário na planilha", obj.usuario_planilha, 4, False
        yield "Setor", obj.setor.nome if obj.setor else "", 3, False
        for campo, valor in (("Tipo", obj.tipo), ("Marca", obj.marca), ("Modelo", obj.modelo),
                             ("Propriedade", obj.propriedade), ("Situação", obj.situacao),
                             ("Memória", f"{obj.memoria_gb}GB" if obj.memoria_gb else ""),
                             ("Observações", obj.observacoes)):
            yield campo, valor, 3, False
    elif isinstance(obj, Setor):
        yield "Nome", obj.nome, 7, True
    elif isinstance(obj, Manutencao):
        yield "Máquina", obj.equipamento.hostname, 2, False
        yield "Categoria", obj.categoria, 3, False
        yield "Tipo", obj.tipo, 3, False
        yield "Descrição", obj.descricao, 3, False
        if obj.data:
            yield "Data", obj.data.strftime("%d/%m/%Y"), 2, False


def _linhas(obj):
    vistos = set()
    for campo, valor, peso, chave in _campos(obj):
        valor = str(valor or "").strip()
        if valor and (campo, valor.lower()) not in vistos:
            vistos.add((campo, valor.lower()))
            yield IndiceBusca(tipo=tipo_de(obj), objeto_id=obj.pk, campo=campo,
                              valor=valor, peso=peso, chave=chave)


def remover(tipo, pk):
    IndiceBusca.objects.filter(tipo=tipo, objeto_id=pk).delete()


@transaction.atomic
def reindexar(obj):
    remover(tipo_de(obj), obj.pk)
    atual = type(obj).objects.filter(pk=obj.pk).first()
    if atual:
        IndiceBusca.objects.bulk_create(_linhas(atual))


@transaction.atomic
def reindexar_tudo():
    IndiceBusca.objects.all().delete()
    consultas = [
        Pessoa.objects.select_related("setor").prefetch_related("apelidos", "equipamentos"),
        Equipamento.objects.select_related("setor", "status_rede").prefetch_related("pessoas"),
        Setor.objects.all(),
        Manutencao.objects.select_related("equipamento"),
    ]
    for consulta in consultas:
        IndiceBusca.objects.bulk_create([linha for obj in consulta for linha in _linhas(obj)], batch_size=1000)


def _achados(termo, aproximado):
    """{(tipo, id): (pontos, campo, valor, exato em identificador)} para um termo."""
    filtro = Q(valor_norm__contains=termo)
    if aproximado:
        filtro |= Q(valor_norm__trigram_word_similar=termo)
    melhores = {}
    for linha in IndiceBusca.objects.filter(filtro):
        valor = linha.valor_norm
        if valor == termo:
            base = 100
        elif valor.startswith(termo):
            base = 80
        elif re.search(r"(?<![a-z0-9])" + re.escape(termo), valor):
            base = 70
        elif termo in valor:
            base = 55
        else:
            base = 20  # aproximado (erro de digitação)
        pontos = base + linha.peso * 2
        chave = (linha.tipo, linha.objeto_id)
        exato = linha.chave and valor == termo
        if chave not in melhores or pontos > melhores[chave][0]:
            melhores[chave] = (pontos, linha.campo, linha.valor, exato, base < 55)
    return melhores


def _termo(parte):
    achados = _achados(parte, False)
    tem_digito = any(c.isdigit() for c in parte)
    # Códigos (IN0176, séries, IPs) só usam aproximação quando nada contém o texto digitado.
    if len(parte) >= 4 and (not tem_digito or not achados):
        achados = _achados(parte, True)
    return achados


def buscar(consulta):
    """Todas as palavras precisam bater em algum campo do mesmo registro."""
    consulta = sem_acento(consulta)[:100]
    if len(consulta) < 2:
        return []
    partes = consulta.split()[:6]
    if len(partes) > 1:
        por_parte = [_termo(p) for p in partes]
        combinados = {}
        for chave in set.intersection(*(set(a) for a in por_parte)):
            achados = [a[chave] for a in por_parte]
            melhor = max(achados, key=lambda x: x[0])
            media = sum(x[0] for x in achados) / len(achados)
            combinados[chave] = (media, melhor[1], melhor[2], False, any(x[4] for x in achados))
        # A frase inteira num único campo vale mais.
        for chave, achado in _achados(consulta, False).items():
            combinados[chave] = (achado[0] + 40, *achado[1:])
    else:
        combinados = _termo(consulta)

    grupos = []
    extras = {"pessoa": ["setor"], "equipamento": ["setor", "status_rede"], "manutencao": ["equipamento"]}
    for tipo, titulo, modelo in GRUPOS:
        do_tipo = sorted(((v, pk) for (t, pk), v in combinados.items() if t == tipo),
                         key=lambda x: (-x[0][0], x[1]))
        if not do_tipo:
            continue
        ids = [pk for _, pk in do_tipo[:LIMITE_POR_GRUPO]]
        consulta_modelo = modelo.objects.select_related(*extras[tipo]) if tipo in extras else modelo.objects
        objetos = consulta_modelo.in_bulk(ids)
        itens = []
        for v, pk in do_tipo[:LIMITE_POR_GRUPO]:
            if pk not in objetos:
                continue
            obj = objetos[pk]
            destino = obj.equipamento if tipo == "manutencao" else obj
            itens.append({"obj": obj, "campo": v[1], "valor": v[2], "pontos": v[0], "exato": v[3],
                          "aproximado": v[4], "url": destino.get_absolute_url()})
        if itens:
            grupos.append({"tipo": tipo, "titulo": titulo, "total": len(do_tipo), "itens": itens})
    grupos.sort(key=lambda g: -g["itens"][0]["pontos"])
    return grupos


def destino_direto(grupos):
    """Se o texto é o identificador exato de um único registro, retorna a URL dele."""
    exatos = {i["url"] for g in grupos for i in g["itens"] if i["exato"]}
    return exatos.pop() if len(exatos) == 1 else None
