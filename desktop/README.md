# Inventário Rápido (desktop)

Busca instantânea do Inventário de TI no Windows, no estilo do PowerToys Run: um atalho abre uma janela
de pesquisa, você digita e navega entre pessoas, máquinas e setores como no site. É **somente consulta**.

O app não acessa o banco: ele lê o sistema web pela API (`/api/v1/`), guarda uma cópia local e
busca na memória. Por isso abre e responde na hora, e continua funcionando se o servidor cair.

## Antes de usar: publicar a API no servidor

O app precisa da versão do sistema web que tem a API (app `api/`). No servidor:

```sh
sh scripts/backup.sh
# atualize o código (git pull ou cópia), sem apagar .env, dados/ e backups/
docker compose up -d --build        # a migração da tabela de tokens roda sozinha
```

## Token de acesso

Cada pessoa usa um token ligado a um usuário do sistema com perfil **Consulta** (ou Administrador).
O token tem as mesmas permissões de leitura do usuário, e o servidor guarda só o hash dele.

```sh
# usuário (se ainda não existir) e token; o token aparece UMA vez, copie e entregue à pessoa
docker compose exec web python manage.py criar_usuario maria --perfil consulta
docker compose exec web python manage.py criar_token maria --nome "notebook da Maria"
```

Também dá para criar e **revogar** em **Admin › API (app desktop) › Tokens de API** (só superusuário).
Desmarcar "ativo" revoga na hora. A coluna "último uso" mostra se o token está sendo usado.

> **HTTPS:** hoje o sistema é acessado por `http://`. Assim, o token e os dados trafegam sem criptografia na
> rede interna. Recomendo ativar SSL no Proxy Host do Nginx Proxy Manager e usar `https://` no app. A tela de
> configurações avisa quando o endereço é `http://`.

## Instalar

Execute `InventarioRapido-1.0.0-instalador.exe`. A instalação é só para o usuário atual e não pede
administrador. Na primeira abertura aparecem as configurações:

- **Servidor:** o endereço do sistema, ex.: `http://inventotron.sistemas.yab.local`
- **Token de API:** o token criado acima. Use **Testar conexão** para conferir. O token fica guardado no
  Gerenciador de Credenciais do Windows, não em arquivo.

O app fica na bandeja (perto do relógio) e, por padrão, inicia com o Windows. Isso pode ser desligado em
Configurações.

### Instalar em várias máquinas já configurado

Crie `config.padrao.json` ao lado do `instalador.iss` antes de gerar o instalador, ou ao lado do
`InventarioRapido.exe` depois de instalado:

```json
{"servidor": "https://inventotron.sistemas.yab.local", "atalho": "Ctrl+Alt+I", "intervalo_minutos": 5}
```

O usuário só precisa informar o próprio token. A configuração do usuário (`%APPDATA%\InventarioRapido\config.json`)
tem prioridade sobre o padrão.

## Usar

| Tecla | Ação |
|---|---|
| **Ctrl+Alt+I** | abre/esconde a busca (configurável) |
| digitar | busca em tudo: nome, matrícula, login, e-mail, máquina, patrimônio, série, MAC, IP, setor, modelo, manutenções… |
| ↑ ↓ / PgUp PgDn | move a seleção |
| **Enter** | abre o item; num campo (IP, matrícula…), **copia** o valor |
| **Esc** | volta (no detalhe) ou esconde a janela |
| **Backspace** (campo vazio), **Alt+←** | volta |
| **Ctrl+O** ou **Ctrl+Enter** | abre o mesmo registro no site |
| **Ctrl+Shift+C** | copia a identificação (nome da máquina / matrícula) |
| **Ctrl+R** ou **F5** | atualiza os dados agora |

Clicar fora da janela também a esconde. O caminho de navegação (ex.: `Busca "joao" › João Silva › IN0176`)
aparece acima do título, e cada parte é clicável.

A busca ignora acentos e maiúsculas, aceita trechos ("joao" encontra "João Silva") e tolera erro de digitação
("jaoo"): esses resultados aparecem marcados como "parecido". Com várias palavras, todas precisam aparecer no
mesmo registro. Sem nada digitado, a janela mostra os registros abertos recentemente.

O status **online/offline** das máquinas vem do monitor do servidor (o mesmo do site), com a hora da última
verificação.

### Trocar o atalho

Use **Configurações** (engrenagem na janela, Ctrl+, ou o menu da bandeja), clique no campo **Atalho** e pressione a
nova combinação. No teclado **ABNT2**, Ctrl+Alt é o mesmo que **AltGr**. Se o atalho atrapalhar a digitação
(ex.: AltGr+Q = `/`), escolha outro, como `Ctrl+Shift+Espaço`. Se outro programa já usar o atalho, o app avisa
na bandeja.

## Sincronização e dados locais

- Ao iniciar, o app lê o cache local e já fica pronto. Depois ele consulta o servidor em segundo plano, a cada
  5 minutos por padrão (configurável). Ctrl+R força a atualização.
- O servidor responde `304 Not Modified` (zero bytes) quando nada mudou. Quando algo muda, o índice completo
  vem comprimido (cerca de 14 KB com a base atual). O detalhe de pessoa e máquina (histórico, eventos de status)
  é buscado ao abrir, sem travar a tela: ela aparece na hora com os dados do índice e completa em seguida.
- Sem servidor, o rodapé mostra `Dados de 14:32 · servidor indisponível`, e a busca continua funcionando.
- O cache (`%LOCALAPPDATA%\InventarioRapido\cache.json.gz`) contém nomes, matrículas e e-mails. Ele fica no
  perfil do usuário do Windows. Desinstalar o app não apaga essa pasta: apague-a à mão se a máquina mudar de dono.
  O registro do app (`app.log`, com os tempos medidos) fica na mesma pasta.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| "API não encontrada no servidor" / "não respondeu como a API" | Publique a versão do sistema web com a API (acima). Confira o endereço. |
| "Token inválido ou revogado" | Gere outro token (`criar_token`) e informe nas configurações. |
| "O usuário do token não tem o perfil Consulta" | Coloque o usuário no grupo Consulta (Admin › Usuários). |
| Atalho não abre | Outro programa usa o atalho: troque nas configurações. |
| Sincronização lenta (~2 s por requisição) com `localhost` | Use `127.0.0.1`: o Windows tenta IPv6 primeiro e espera a falha. |

## Desenvolvimento

Requer Python 3.12 ou mais novo (testado com 3.14).

```powershell
cd desktop
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m inventario_rapido          # rodar a partir do código
.venv\Scripts\python -m unittest discover -s testes -t .
```

Gerar o executável e o instalador:

```powershell
.venv\Scripts\pyinstaller --noconfirm InventarioRapido.spec          # dist\InventarioRapido\
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" instalador.iss  # dist\InventarioRapido-1.0.0-instalador.exe
```

Medir os tempos reais (abre o app, dispara o atalho, digita e lê os tempos do log; usa uma pasta temporária e
não mexe na sua configuração):

```powershell
$env:INVENTARIO_RAPIDO_TOKEN = "itk_..."
.venv\Scripts\python ferramentas\medir.py --servidor http://127.0.0.1:8085 --exe dist\InventarioRapido\InventarioRapido.exe --maquina IN0132
```

### Arquitetura

| Arquivo | Função |
|---|---|
| `app.py` | instância única (mutex + pipe local), bandeja, atalho, início com o Windows |
| `janela.py` | janela criada uma vez e só escondida/mostrada; teclado, histórico, breadcrumb, medições |
| `dados.py` | índice em memória e busca (mesmas regras de pontuação de `inventario/busca.py`), sem Qt |
| `telas.py` | linhas dos resultados e das telas de detalhe (mesmo conteúdo do site) |
| `lista.py` | lista desenhada à mão (rápida), com destaque do trecho encontrado |
| `sincronizacao.py` | cache em disco, sincronização com ETag e detalhes, sempre fora da thread da interface |
| `api.py` | cliente HTTP (urllib, gzip, If-None-Match) |
| `windows.py` | RegisterHotKey, registro "Run", foco e cantos arredondados |
