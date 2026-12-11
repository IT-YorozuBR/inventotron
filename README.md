# Inventário de TI

Inventário interno com busca global. Django + PostgreSQL + HTMX, tudo em Docker.

| Serviço   | Função |
|-----------|--------|
| `web`     | Aplicação (Gunicorn), container `inventotron`, porta 8000 só na rede do Nginx Proxy Manager |
| `db`      | PostgreSQL, volume `pgdata`, sem porta exposta no servidor |
| `monitor` | Verifica periodicamente quais máquinas estão online |

## Subir do zero

Requisitos: Docker com Docker Compose.

1. Copie `.env.example` para `.env` e troque `SECRET_KEY` e `POSTGRES_PASSWORD` por valores longos e aleatórios.
2. Confira `ALLOWED_HOSTS` (endereço do Proxy Host) e `DNS_SUFFIX` (domínio interno).
   A rede `nginx-proxy-manager_default` precisa existir (Nginx Proxy Manager rodando no servidor).
3. Coloque as planilhas em `./dados/`.
4. Suba, crie o administrador e importe:

```sh
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py importar_planilhas
```

5. No Nginx Proxy Manager, crie um Proxy Host `inventotron.sistemas.yab.local` → `http`, Forward
   Hostname `inventotron`, Forward Port `8000`. Acesse `http://inventotron.sistemas.yab.local`.

> `POSTGRES_PASSWORD` só é aplicada na primeira criação do banco.

## Usuários e perfis

| Perfil | Pode |
|--------|------|
| Consulta | buscar e visualizar |
| Administrador | tudo acima, cadastrar e editar, importar, resolver pendências, "verificar agora" |

```sh
docker compose exec web python manage.py criar_usuario maria --perfil consulta
docker compose exec web python manage.py criar_usuario jose --perfil administrador
```

O superusuário (`createsuperuser`) é quem cria e altera usuários pela tela **Admin > Usuários**.
Basta colocar a pessoa no grupo `Consulta` ou `Administrador`.

## Listas, relatórios e cadastro
- **Máquinas, Pessoas, Setores, Manutenções:** listas com filtros, ordenação pelo título da coluna e
  **Exportar Excel** (respeita os filtros).
- **Relatórios:** totais e distribuições das máquinas ativas e itens a verificar; cada número abre a lista.
- **Cadastro e edição:** botões **+ Novo** e **editar** (perfil Administrador). Exclusão é feita em **Admin**.
- Registros criados à mão nunca são marcados como ausentes. Em registros vindos da planilha, a próxima
  importação prevalece.

## Importar e reimportar

### Pela tela
Botão **Importar / Atualizar dados**: envie arquivos `.xlsx`/`.csv` ou analise a pasta `./dados/`.
O sistema mostra a prévia; só grava após **Confirmar**. Cada importação fica no histórico com uma
cópia dos arquivos.

### Pela linha de comando
```sh
docker compose exec web python manage.py importar_planilhas --previa --detalhes   # só mostra
docker compose exec web python manage.py importar_planilhas                       # grava
```

### Formato esperado
O tipo de cada aba é reconhecido pelo cabeçalho (primeira linha). Outras abas são ignoradas.

- **Colaboradores:** `Matrícula`, `Colaborador (a)`; opcional `Cargo`. A data de nascimento não é importada.
- **Equipamentos:** `Tipo de Equipamento`, `Nome da Máquina` e as demais colunas da planilha atual;
  opcionais `IP` e `Patrimônio`.

### Regras
- **Chaves:** matrícula para pessoas; nome da máquina para equipamentos (nomes repetidos são
  separados por número de série e depois MAC).
- **A planilha vence** edições manuais; **célula vazia não apaga**. A prévia mostra campo a campo.
  Exceções que espelham a planilha mesmo vazias: o texto "usuário na planilha" e os vínculos
  máquina–pessoa que vieram dela (vínculos criados no Admin são mantidos).
- **Nada é apagado:** o que sumiu vira inativo; decida em **Não encontrados**.
  Só são marcados os tipos presentes nos arquivos importados. Por isso, envie a lista
  **completa** de cada tipo: um recorte deixaria o restante inativo.
- **Transação única:** se algo falhar, nada é gravado. Linhas inválidas são puladas e listadas.
- **E-mails:** `@YAB`, `@yab.com.br` e `nome.sobrenome` sem domínio viram `@yorozu.com.br`.

### Pendências de vínculo
A planilha de equipamentos não tem matrícula. O sistema cruza nomes e logins com a lista de
colaboradores; o que for duvidoso aparece em **Pendências**. A decisão é lembrada nas próximas
importações. Os textos que não são pessoas (`Servidor`, `JAPAO`…) e as contas genéricas
(`Qualidade`, `Portaria`…) estão em `inventario/importador.py`.

## Monitor de status

Para cada máquina ativa: usa o IP cadastrado e/ou o IP do DNS; tenta ping e, se falhar, as portas
TCP 445, 135 e 3389. Avisa quando o IP cadastrado difere do DNS.

- Intervalo, concorrência, portas e sufixo DNS: `.env` (depois, `docker compose up -d`).
- Máquinas com nome repetido (ex.: `VM-AP`) ou nome com espaço só são verificadas com IP cadastrado.
- Testar: `docker compose exec monitor python manage.py monitor --uma-vez`
- Testar o ping de dentro do container:
  `docker compose exec monitor python -c "from icmplib import ping; print(ping('IP_DO_GATEWAY', privileged=False).is_alive)"`
- Logs: `docker compose logs -f monitor`

Se os nomes não resolverem no servidor, confira `DNS_SUFFIX` e, se preciso, informe o DNS interno
no `docker-compose.yml` (chave `dns:` dos serviços `web` e `monitor`).

Integração futura com Microsoft Graph/Intune: ver `inventario/integracoes/base.py` e o modelo
`DadosExternos`. Não está implementada.

## API do app desktop (Inventário Rápido)

Somente leitura, usada pelo app de busca para Windows (pasta `desktop/`, ver `desktop/README.md`).
Exige um **token de API** no cabeçalho `Authorization: Bearer <token>`. A sessão do site não vale aqui.
O token tem as permissões de leitura do usuário dono (perfil Consulta ou Administrador).

```sh
docker compose exec web python manage.py criar_token maria --nome "notebook da Maria"   # mostra o token uma vez
```

Para revogar: **Admin › API (app desktop) › Tokens de API**, desmarcando "ativo" (só superusuário). O banco guarda
apenas o hash do token.

| Endpoint (GET) | Conteúdo |
|---|---|
| `/api/v1/eu/` | testa token e conexão |
| `/api/v1/indice/` | pessoas, máquinas, setores, vínculos e manutenções em formato enxuto (`campos` + `linhas`), com ETag (`304` se nada mudou) |
| `/api/v1/status/` | status de rede do monitor por máquina, com ETag |
| `/api/v1/maquinas/<id>/` | detalhe: status, histórico de usuários, eventos de status, homônimos e repetidos |
| `/api/v1/pessoas/<id>/` | detalhe: histórico de máquinas, apelidos na planilha |

As respostas saem comprimidas com gzip. Se o Proxy Host usar só `http://`, o token trafega aberto na rede:
prefira ativar HTTPS no Nginx Proxy Manager.

## Atualizar a versão do sistema

```sh
sh scripts/backup.sh          # Windows: .\scripts\backup.ps1
# substitua o código (git pull ou cópia dos arquivos), sem apagar .env, dados/ e backups/
docker compose up -d --build  # as migrações do banco rodam sozinhas
docker compose logs --tail 30 web
```

## Backup e restauração

Backup (banco em `backups/*.dump`, planilhas importadas em `backups/arquivos/`; apaga dumps com
mais de 30 dias):

```sh
sh scripts/backup.sh
.\scripts\backup.ps1
```

Agendamento, todo dia às 22h:

```sh
# Linux (crontab -e)
0 22 * * * cd /caminho/inventario && sh scripts/backup.sh >> backups/backup.log 2>&1
```
```powershell
# Windows (PowerShell como administrador)
schtasks /Create /TN "Backup Inventario" /SC DAILY /ST 22:00 /TR "powershell -ExecutionPolicy Bypass -File C:\caminho\inventario\scripts\backup.ps1"
```

Restauração (substitui o banco atual; pede confirmação):

```sh
sh scripts/restaurar.sh inventario-AAAAMMDD-HHMMSS.dump
.\scripts\restaurar.ps1 inventario-AAAAMMDD-HHMMSS.dump
```

Para devolver as planilhas guardadas: `docker compose cp backups/arquivos/. web:/app/arquivos`.

Copie a pasta `backups/` e o `.env` para outra máquina: backup no mesmo disco não protege de falha do servidor.

## Dados pessoais e segurança
- `dados/`, `backups/` e as cópias das importações contêm dados pessoais (inclusive nascimento, se
  a coluna estiver no arquivo). Restrinja o acesso a essas pastas no servidor.
- O acesso é só pelo Nginx Proxy Manager; o container não publica porta. Se o Proxy Host usar
  HTTPS, preencha `CSRF_TRUSTED_ORIGINS` com o endereço `https://...`.

## Desenvolvimento
```sh
docker compose run --rm --user root web python manage.py test inventario
```
